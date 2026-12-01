#!/usr/bin/env python3
"""MiniV Health API v2 — local status endpoint, Stack Home SPA host and optional token-guarded control.

Read-only by default. Control (start/stop/restart, smoke) is opt-in: the unit must set
MINIV_STACK_ALLOW_CONTROL=1 and requests must carry X-Miniv-Token matching the admin token file.
Binds 127.0.0.1 only unless MINIV_HEALTH_BIND is set explicitly (LAN exposure is opt-in;
keep control off unless the token file exists). Environment:
  MINIV_STACK_HOME         install prefix (default ~/.local/share/miniv-stack)
  MINIV_ROUTER_URL         router base URL (default http://127.0.0.1:9161)
  MINIV_HEALTH_PORT        listen port (default 8788)
  MINIV_HEALTH_BIND        listen address (default 127.0.0.1; e.g. LAN IP or 0.0.0.0)
  MINIV_STACK_ALLOW_CONTROL "1" enables POST /api/control and /api/smoke (default off)
  MINIV_ADMIN_TOKEN_FILE   default $MINIV_STACK_HOME/state/admin.token
  MINIV_MAINTENANCE_LOCK   default ~/.cache/miniv-router-maintenance.lock
  MINIV_SELECTOR_LEASE     default /run/user/<uid>/pi-dev-selector-lease
  MINIV_LANES_CONFIG       default $MINIV_STACK_HOME/lanes/config/miniv-lanes.json
  MINIV_RESTART_WAIT       seconds to wait for router readiness after restart (default 240)
"""
from __future__ import annotations

import hmac
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "2.1.0"
SERVICE_UNITS = (  # kind, unit, probe url (optional)
    ("router", "miniv-router.service", "{router}/health"),
    ("health", "miniv-health-api.service", None),
    ("optional", "wiki-llm.service", "http://127.0.0.1:9120/"),
    ("optional", "local-librarian-mcp.service", None),
)
CONTROL_SERVICE_UNITS = {"wiki-llm.service", "local-librarian-mcp.service"}  # fixed extras; stack units are discovered from systemd
CONTROL_ACTIONS = ("start", "stop", "restart", "reset-failed")  # reset-failed only applies to service: targets
SELF_UNIT = "miniv-health-api.service"  # the API never restarts itself from a request
LANE_TEMPLATE = "miniv-lane@"
SAFE_UNIT_RE = re.compile(r"^(miniv-[a-z0-9@._-]+|wiki-llm\.service|local-librarian-mcp\.service)$")
DOC_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.md$")


def run(args: list[str], timeout: int = 6) -> tuple[int, str]:
    try:
        cp = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return cp.returncode, (cp.stdout or cp.stderr).strip()
    except Exception as exc:  # surfaced as bounded diagnostic, never crashes the API
        return 255, f"{type(exc).__name__}: {exc}"


def http_get(url: str, timeout: float = 4.0) -> tuple[bool, object]:
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json,text/plain;q=0.9,*/*;q=0.8"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(2_000_000).decode("utf-8", "replace")
            return True, body
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def http_json(url: str, timeout: float = 4.0) -> tuple[bool, object]:
    ok, body = http_get(url, timeout)
    if not ok:
        return False, body
    try:
        return True, json.loads(str(body))
    except Exception as exc:
        return False, f"invalid JSON: {type(exc).__name__}"


class App:
    def __init__(self, env: dict[str, str] | None = None) -> None:
        e = dict(os.environ if env is None else env)
        self.home = Path(e.get("MINIV_STACK_HOME") or Path.home() / ".local/share/miniv-stack")
        self.router = (e.get("MINIV_ROUTER_URL") or "http://127.0.0.1:9161").rstrip("/")
        self.port = int(e.get("MINIV_HEALTH_PORT") or "8788")
        self.bind = e.get("MINIV_HEALTH_BIND") or "127.0.0.1"
        self.allow_control = e.get("MINIV_STACK_ALLOW_CONTROL", "0") == "1"
        self.token_file = Path(e.get("MINIV_ADMIN_TOKEN_FILE") or self.home / "state/admin.token")
        self.maintenance_lock = Path(e.get("MINIV_MAINTENANCE_LOCK") or Path.home() / ".cache/miniv-router-maintenance.lock")
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        self.selector_lease = Path(e.get("MINIV_SELECTOR_LEASE") or f"/run/user/{uid}/pi-dev-selector-lease")
        self.lanes_config = Path(e.get("MINIV_LANES_CONFIG") or self.home / "lanes/config/miniv-lanes.json")
        self.restart_wait = int(e.get("MINIV_RESTART_WAIT") or "240")
        self.ui = self.home / "ui/miniv-stack-home.html"
        self.docs = self.home / "docs"
        self.recipes = self.home / "recipes"
        self.presets_ini = self.home / "router/miniv-router-models.ini"
        self.build_info = self.home / "state/build-info.json"

    # ------------------------------------------------------------ collection
    def lanes(self) -> list[str]:
        try:
            data = json.loads(self.lanes_config.read_text(encoding="utf-8"))
            return [str(l.get("name")) for l in data.get("lanes", []) if l.get("name")]
        except Exception:
            return []

    def services(self) -> list[dict[str, object]]:
        units = [(k, u, p) for k, u, p in SERVICE_UNITS] + [("lane", f"{LANE_TEMPLATE}{n}", None) for n in self.lanes()]
        out: list[dict[str, object]] = []
        for kind, unit, probe in units:
            code, text = run(["systemctl", "--user", "show", unit, "-p", "ActiveState", "-p", "NRestarts", "-p", "ActiveEnterTimestamp"])
            # real systemctl prints the properties in ITS OWN (alphabetical) order, not the requested one: parse Key=Value, never positionally
            props: dict[str, str] = {}
            for ln in text.splitlines():
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    props[k.strip()] = v.strip()
            active = props.get("ActiveState", "unknown") if code == 0 and props else "unknown"
            nrestarts: object = props.get("NRestarts") if code == 0 else None
            since = props.get("ActiveEnterTimestamp", "") if code == 0 else ""
            row: dict[str, object] = {"kind": kind, "unit": unit, "active": active, "nrestarts": nrestarts, "since": since, "probe": None}
            if probe and active == "active":
                ok, details = http_get(probe.format(router=self.router), 3.0)
                row["probe"] = {"ok": ok, "details": details if isinstance(details, str) else "HTTP 200"}
            out.append(row)
        return out

    def timers(self) -> list[str]:
        code, text = run(["systemctl", "--user", "list-timers", "--all", "--no-legend", "--no-pager"])
        if code != 0:
            return []
        return [line.rstrip() for line in text.splitlines() if "miniv-" in line]

    STACK_UNIT_PREFIXES = ("miniv-", "wiki-llm", "local-librarian-mcp")

    def failed_units(self) -> tuple[list[str], list[str]]:
        """(stack_failed, other_failed): only THIS stack's units degrade the status; failures of unrelated host
        units are reported separately so the Command Center never mixes foreign failures into its health."""
        code, text = run(["systemctl", "--user", "--failed", "--no-legend", "--plain", "--no-pager"])
        if code not in (0, 1):
            return [], []
        rows = [line.strip() for line in text.splitlines() if line.strip()]
        stack = [r for r in rows if r.split()[0].startswith(self.STACK_UNIT_PREFIXES)]
        return stack[:30], [r for r in rows if r not in stack][:30]

    def stack_units(self) -> list[dict[str, object]]:
        """Every service/timer unit of THIS stack known to systemd (services, timers, watchdogs, failed ones).
        Empty without a user bus (tests, --no-start installs): nothing is invented."""
        code, text = run(["systemctl", "--user", "list-units", "--all", "--type=service,timer", "--no-legend", "--plain", "--no-pager"], 10)
        if code != 0:
            return []
        out: list[dict[str, object]] = []
        for ln in text.splitlines():
            parts = ln.split()
            if len(parts) < 4 or not parts[0].startswith(self.STACK_UNIT_PREFIXES):
                continue
            out.append({"unit": parts[0], "load": parts[1], "active": parts[2], "sub": parts[3], "description": " ".join(parts[4:])})
        return out

    def controllable_services(self) -> list[str]:
        """Units the control plane may act on through service:<unit>: the stack's services and timers, except the
        router (own guarded path: restart only, fail-closed), the API itself and lane templates (lane:<name> path)."""
        skip = {"miniv-router.service", SELF_UNIT}
        found = {str(u["unit"]) for u in self.stack_units() if str(u["unit"]) not in skip and "@" not in str(u["unit"])}
        return sorted(found | CONTROL_SERVICE_UNITS)

    def active_recipe(self) -> dict[str, object] | None:
        """The command the router unit really runs, read from systemd (read-only): compiled binary + flags + cwd.
        This is the only 'recipe' that is guaranteed to match what is serving right now."""
        code, text = run(["systemctl", "--user", "show", "miniv-router.service", "-p", "ExecStart", "--value"], 10)
        if code != 0:
            return None
        argv: list[str] = []
        for block in text.split("\n"):
            m = re.search(r"argv\[\]=(.*?)(?: ; |}$)", block.strip())
            if m:
                try:
                    argv = shlex.split(m.group(1))
                except ValueError:
                    argv = m.group(1).split()
        if not argv:
            return None
        code, cwd = run(["systemctl", "--user", "show", "miniv-router.service", "-p", "WorkingDirectory", "--value"], 10)
        return {"unit": "miniv-router.service", "source": "systemd", "argv": argv, "cwd": cwd.strip() if code == 0 and cwd.strip() else None}

    def presets(self) -> list[dict[str, object]]:
        try:
            import configparser
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            cp.optionxform = str  # type: ignore[assignment]  # keep dashes/case verbatim
            cp.read_string(self.presets_ini.read_text(encoding="utf-8"))
        except Exception:
            return []
        out = []
        for sec in cp.sections():
            if sec == "*" or not cp.has_option(sec, "model"):  # [*] is the global section; model sections carry model=
                continue
            g = cp.options(sec)

            def get(k: str, _cp=cp, _sec=sec, _g=g) -> str:
                return _cp.get(_sec, k).strip() if k in _g else ""

            path = get("model")
            out.append({
                "name": sec.split(":", 1)[1] if sec.startswith("model:") else sec, "alias": get("alias"),
                "model_file": os.path.basename(path.replace("__MINIV_MODELS_DIR__", "<models>")) if path else "",
                "model_path": path.replace("__MINIV_MODELS_DIR__", "<models>"), "ctx": get("ctx-size"), "cache_type_k": get("cache-type-k"),
                "cache_type_v": get("cache-type-v"), "spec_type": get("spec-type"), "reasoning_budget": get("reasoning-budget"), "n_gpu_layers": get("n-gpu-layers"),
            })
        return out

    @staticmethod
    def parse_metrics(text: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "{" in line:
                continue
            name, _, value = line.rpartition(" ")
            try:
                out[name.replace("llamacpp:", "")] = float(value)
            except ValueError:
                continue
        return out

    def model_detail(self, model_id: str) -> tuple[list[dict[str, object]], dict[str, float], dict[str, object]]:
        q = urllib.parse.urlencode({"model": model_id})
        ok, slots = http_json(f"{self.router}/slots?{q}")
        slot_rows = []
        if ok and isinstance(slots, list):
            for s in slots:
                slot_rows.append({k: s.get(k) for k in ("id", "is_processing", "n_ctx", "speculative", "n_prompt_tokens", "n_prompt_tokens_processed", "n_prompt_tokens_cache")})
        ok, mtext = http_get(f"{self.router}/metrics?{q}")
        metrics = self.parse_metrics(mtext) if ok and isinstance(mtext, str) else {}
        derived: dict[str, object] = {
            "decode_tps": metrics.get("predicted_tokens_seconds"),
            "prefill_tps": metrics.get("prompt_tokens_seconds"),
            "prompt_tokens_total": metrics.get("prompt_tokens_total"),
            "tokens_predicted_total": metrics.get("tokens_predicted_total"),
            "requests_processing": metrics.get("requests_processing"),
            "requests_deferred": metrics.get("requests_deferred"),
        }
        d, a = metrics.get("spec_decode_num_draft_tokens_total"), metrics.get("spec_decode_num_accepted_tokens_total")
        derived["spec_accept"] = round(a / d, 3) if d and a is not None else None
        return slot_rows, metrics, derived

    def router_status(self) -> dict[str, object]:
        out: dict[str, object] = {"url": self.router, "ok": False, "health": None, "error": None, "props": None, "models": []}
        ok, health = http_json(f"{self.router}/health")
        if not ok:
            out["error"] = health
            return out
        out["ok"] = True
        out["health"] = health
        ok, props = http_json(f"{self.router}/props")
        if ok and isinstance(props, dict):
            out["props"] = {k: props.get(k) for k in ("role", "build_info", "max_instances", "model_alias")}
        ok, data = http_json(f"{self.router}/v1/models")
        if not ok or not isinstance(data, dict):
            out["error"] = data if not ok else "unexpected /v1/models payload"
            return out
        for m in data.get("data", []):
            st = m.get("status") if isinstance(m.get("status"), dict) else {}
            arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
            row: dict[str, object] = {
                "id": m.get("id"), "status": st.get("value", "unknown"), "source": m.get("source"),
                "aliases": m.get("aliases") or [], "input_modalities": arch.get("input_modalities"),
                "slots": [], "metrics": {}, "derived": {},
            }
            if row["status"] == "loaded":
                try:
                    row["slots"], row["metrics"], row["derived"] = self.model_detail(str(row["id"]))
                except Exception as exc:
                    row["derived"] = {"error": f"{type(exc).__name__}"}
            out["models"].append(row)
        return out

    def slots_busy(self) -> bool:
        for m in self.router_status()["models"]:  # type: ignore[union-attr]
            for s in m.get("slots", []):  # type: ignore[union-attr]
                if s.get("is_processing"):
                    return True
        return False

    def host_status(self) -> dict[str, object]:
        host: dict[str, object] = {"os": sys.platform, "cpus": os.cpu_count(), "gpu": None, "build": None}
        try:
            host["kernel"], host["arch"] = os.uname().release, os.uname().machine
        except Exception:
            pass
        try:
            mi = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                k, _, v = line.partition(":")
                mi[k] = int(v.split()[0]) * 1024
            host["mem_total_gb"] = round(mi.get("MemTotal", 0) / 2**30, 1)
            host["mem_available_gb"] = round(mi.get("MemAvailable", 0) / 2**30, 1)
            host["loadavg"] = [round(x, 2) for x in os.getloadavg()]
            host["uptime_s"] = int(float(Path("/proc/uptime").read_text().split()[0]))
        except Exception:
            pass
        try:
            du = shutil.disk_usage(self.home if self.home.exists() else Path.home())
            host["disk"] = {"total_gb": round(du.total / 2**30, 1), "free_gb": round(du.free / 2**30, 1)}
        except Exception:
            host["disk"] = None
        gpu: dict[str, object] = {"vendor": None, "name": None, "source": None}
        try:  # amdgpu sysfs (Linux)
            for c in sorted(Path("/sys/class/drm").glob("card[0-9]/device")):
                ven = (c / "vendor").read_text().strip()
                if ven != "0x1002":
                    continue
                name = (c / "product_name").read_text().strip() if (c / "product_name").exists() else None
                gpu.update({"vendor": "amd", "name": name, "source": "amdgpu-sysfs"})
                for key, f in (("busy_pct", "gpu_busy_percent"), ("vram_used_mb", "mem_info_vram_used"), ("vram_total_mb", "mem_info_vram_total"), ("gtt_used_mb", "mem_info_gtt_used")):
                    p = c / f
                    if p.exists():
                        try:
                            v = int(p.read_text().strip())
                            gpu[key] = round(v / 2**20) if key.endswith("_mb") else v
                        except ValueError:
                            pass
                break
        except Exception:
            pass
        if not gpu["vendor"] and shutil.which("nvidia-smi"):
            code, text = run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"], 4)
            if code == 0 and text:
                parts = [p.strip() for p in text.splitlines()[0].split(",")]
                try:
                    gpu.update({"vendor": "nvidia", "name": parts[0], "source": "nvidia-smi", "busy_pct": int(parts[1]), "vram_used_mb": int(parts[2]), "vram_total_mb": int(parts[3])})
                except (IndexError, ValueError):
                    pass
        host["gpu"] = gpu
        try:
            host["build"] = json.loads(self.build_info.read_text(encoding="utf-8"))
        except Exception:
            pass
        return host

    def guards(self) -> dict[str, object]:
        reasons: list[str] = []
        lock = self.maintenance_lock.exists()
        lease = self.selector_lease.exists()
        busy = self.slots_busy()
        if lock:
            reasons.append(f"maintenance lock present: {self.maintenance_lock}")
        if lease:
            reasons.append(f"selector lease present: {self.selector_lease}")
        if busy:
            reasons.append("a router slot is processing a request")
        return {"maintenance_lock": lock, "selector_lease": lease, "slot_busy": busy, "router_restart_safe": not reasons, "reasons": reasons}

    def status(self) -> dict[str, object]:
        services = self.services()
        failed, other_failed = self.failed_units()
        router = self.router_status()
        router_live = any(s["unit"] == "miniv-router.service" and s["active"] == "active" for s in services)
        overall = "ok" if router_live and router["ok"] and not failed else "degraded"
        return {
            "generated": datetime.now(timezone.utc).isoformat(),
            "status": overall,
            "api": {"version": VERSION, "control": {"enabled": self.allow_control, "token_provisioned": self.token_file.exists()}},
            "router": router, "presets": self.presets(), "services": services, "timers": self.timers(), "failed": failed,
            "other_failed": other_failed,
            "host": self.host_status(), "guards": self.guards(),
            "stack_units": self.stack_units(), "control_units": self.controllable_services(), "recipe": self.active_recipe(),
        }

    # ------------------------------------------------------------ control
    def token_ok(self, provided: str) -> bool:
        try:
            expected = self.token_file.read_text(encoding="utf-8").strip()
        except Exception:
            return False
        return bool(expected) and hmac.compare_digest(provided.strip(), expected)

    def router_ready(self) -> tuple[bool, str]:
        ok, h = http_json(f"{self.router}/health", 2.0)
        if not (ok and isinstance(h, dict) and h.get("status") == "ok"):
            return False, str(h)
        ok, data = http_json(f"{self.router}/v1/models", 2.0)
        if ok and isinstance(data, dict) and any((m.get("status") or {}).get("value") == "loaded" for m in data.get("data", [])):
            return True, "health ok, model loaded"
        return False, "health ok, waiting for a loaded model"

    def control(self, action: str, target: str) -> tuple[int, dict[str, object]]:
        if action not in CONTROL_ACTIONS:
            return 400, {"error": "action must be start|stop|restart|reset-failed"}
        if target == "router":
            if action != "restart":
                return 400, {"error": "router only supports restart"}
            g = self.guards()
            if not g["router_restart_safe"]:  # fail-closed: never restart with lock/lease/busy slot
                return 409, {"error": "router restart refused (fail-closed)", "reasons": g["reasons"]}
            time.sleep(2.0)
            if self.slots_busy():  # second idle check, spaced from the first
                return 409, {"error": "router restart refused (slot became busy)", "reasons": ["slot busy on second check"]}
            code, text = run(["systemctl", "--user", "restart", "miniv-router.service"], 90)
            if code != 0:
                return 500, {"error": f"systemctl restart failed: {text[:200]}"}
            t0 = time.time()
            ready, last = False, "no response"
            while time.time() - t0 < self.restart_wait:
                ready, last = self.router_ready()
                if ready:
                    break
                time.sleep(1.0)
            return (200 if ready else 504), {"ok": ready, "elapsed_s": round(time.time() - t0, 1), "last": last, "target": "miniv-router.service", "action": "restart"}
        if target.startswith("lane:"):
            name = target[5:]
            if action == "reset-failed":
                return 400, {"error": "reset-failed only applies to service:<unit>"}
            if name not in self.lanes():
                return 404, {"error": f"unknown lane: {name}"}
            code, text = run(["systemctl", "--user", action, f"{LANE_TEMPLATE}{name}"], 60)
            return (200 if code == 0 else 500), {"ok": code == 0, "target": f"{LANE_TEMPLATE}{name}", "action": action, "details": text[:200]}
        if target.startswith("service:"):
            unit = target[8:]
            if unit not in self.controllable_services():  # fail-closed: only units systemd knows as ours, never the router or the API itself
                return 404, {"error": f"service not controllable: {unit}"}
            code, text = run(["systemctl", "--user", action, unit], 60)
            return (200 if code == 0 else 500), {"ok": code == 0, "target": unit, "action": action, "details": text[:200]}
        return 404, {"error": "target must be router | lane:<name> | service:<unit>"}

    def smoke(self) -> tuple[int, dict[str, object]]:
        script = self.home / "bin/miniv-router-smoke"
        if not script.exists():
            return 404, {"error": f"smoke script not found: {script}"}
        code, text = run([str(script)], 300)
        return (200 if code == 0 else 502), {"ok": code == 0, "rc": code, "output": "\n".join(text.splitlines()[-60:])}

    def journal(self, unit: str, n: int) -> tuple[int, dict[str, object]]:
        if not SAFE_UNIT_RE.match(unit):
            return 400, {"error": "unit not allowed"}
        code, text = run(["journalctl", "--user", "-u", unit, "-n", str(n), "--no-pager", "-o", "short-iso"], 10)
        return 200, {"unit": unit, "lines": text.splitlines() if code == 0 else [f"journalctl rc={code}: {text[:200]}"]}

    def _md_list(self, folder: Path, group: str) -> list[dict[str, object]]:
        try:
            return [{"name": p.name, "bytes": p.stat().st_size, "group": group} for p in sorted(folder.glob("*.md"))]
        except Exception:
            return []

    def docs_list(self) -> list[dict[str, object]]:
        return self._md_list(self.docs, "runbook")

    def recipes_list(self) -> list[dict[str, object]]:
        return self._md_list(self.recipes, "recipe")

    def resolve_doc(self, name: str, group: str | None = None) -> Path | None:
        """The name must be a plain .md file that stays inside its folder. With a group (`runbook` | `recipe`) only that
        folder is searched, so two files called README.md stay addressable; without it, runbooks first, then recipes."""
        if not DOC_NAME_RE.match(name):
            return None
        folders = {"runbook": (self.docs,), "recipe": (self.recipes,)}.get(group or "", (self.docs, self.recipes))
        for folder in folders:
            f = (folder / name).resolve()
            if folder.resolve() in f.parents and f.is_file():
                return f
        return None


APP = App()


class Handler(BaseHTTPRequestHandler):
    server_version = "MiniVHealthAPI/" + VERSION

    def _send(self, status: int, ctype: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _json(self, status: int, payload: object) -> None:
        self._send(status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False, default=str).encode())

    def _authorized(self) -> tuple[bool, int, str]:
        if not APP.allow_control:
            return False, 403, "control disabled: set MINIV_STACK_ALLOW_CONTROL=1 in a unit drop-in to enable"
        provided = self.headers.get("X-Miniv-Token", "")
        if not provided:
            return False, 401, "missing X-Miniv-Token"
        if not APP.token_ok(provided):
            return False, 401, "invalid token"
        return True, 0, ""

    def do_GET(self) -> None:  # noqa: C901 - flat router is easier to audit
        parsed = urllib.parse.urlparse(self.path)
        path, query = parsed.path, urllib.parse.parse_qs(parsed.query)
        if path in ("/", "/index.html"):
            if APP.ui.exists():
                self._send(200, "text/html; charset=utf-8", APP.ui.read_bytes())
            else:
                self._send(404, "text/plain; charset=utf-8", b"Stack Home UI not installed (ops/ui/miniv-stack-home.html missing in <prefix>/ui).\n")
            return
        if path == "/health":
            services = APP.services()
            failed, _other_failed = APP.failed_units()
            router_live = any(s["unit"] == "miniv-router.service" and s["active"] == "active" for s in services)
            def _pd(s: dict[str, object]) -> object:
                p = s.get("probe")
                return p["details"] if isinstance(p, dict) else f"systemd={s['active']}"

            payload: dict[str, object] = {str(s["unit"]).replace(".service", ""): {"status": "LIVE" if s["active"] == "active" else "DOWN", "details": _pd(s)} for s in services}
            payload["status"] = "ok" if router_live and not failed else "degraded"
            payload["_meta"] = {"generated": datetime.now(timezone.utc).isoformat(), "failed_units": len(failed), "failed_unit_rows": failed[:20]}
            self._json(200, payload)
            return
        if path == "/api/status":
            self._json(200, APP.status())
            return
        if path == "/api/docs":
            self._json(200, {"docs": APP.docs_list() + APP.recipes_list()})
            return
        if path.startswith("/docs/"):
            name = path[len("/docs/"):]
            group = None
            if "/" in name:  # /docs/<runbook|recipe>/<name>: addresses a file that exists in both folders (README.md)
                group, _, name = name.partition("/")
                if group not in ("runbook", "recipe"):
                    self._json(400, {"error": "invalid doc group"})
                    return
            if not DOC_NAME_RE.match(name):
                self._json(400, {"error": "invalid doc name"})
                return
            f = APP.resolve_doc(name, group)
            if f is None:
                self._json(404, {"error": "doc not found"})
                return
            self._send(200, "text/plain; charset=utf-8", f.read_bytes())
            return
        if path == "/api/journal":
            unit = (query.get("unit") or [""])[0]
            try:
                n = min(max(int((query.get("n") or ["80"])[0]), 1), 300)
            except ValueError:
                n = 80
            code, payload = APP.journal(unit, n)
            self._json(code, payload)
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        allowed, code, msg = self._authorized()
        if not allowed:
            self._json(code, {"error": msg})
            return
        if path == "/api/smoke":
            code, payload = APP.smoke()
            self._json(code, payload)
            return
        if path == "/api/control":
            try:
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0 or length > 4096:
                    raise ValueError("bad length")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self._json(400, {"error": "invalid JSON body"})
                return
            code, payload = APP.control(str(body.get("action") or ""), str(body.get("target") or ""))
            self._json(code, payload)
            return
        self._json(404, {"error": "not found"})

    def log_message(self, fmt: str, *args: object) -> None:
        return


def main() -> int:
    global APP
    APP = App()
    server = ThreadingHTTPServer((APP.bind, APP.port), Handler)
    server.daemon_threads = True
    print(f"miniv-health-api v{VERSION} on http://{APP.bind}:{APP.port}/  home={APP.home} control={'on' if APP.allow_control else 'off'}", flush=True)
    if APP.bind not in ("127.0.0.1", "localhost", "::1"):
        print(f"WARNING: listening on {APP.bind} (non-loopback). LAN exposure is opt-in; keep MINIV_STACK_ALLOW_CONTROL unset unless the token file exists.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
