#!/usr/bin/env python3
"""Truth-based MiniV router watchdog; stdlib-only and maintenance-aware."""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:9161"
MODEL = "architect-35b-q6"
HOME = Path.home()
MAINTENANCE = HOME / ".cache" / "miniv-router-maintenance.lock"
RUN_LOCK = HOME / ".cache" / "miniv-router-watchdog.lock"
EVENTS = HOME / "__MINIV_STACK_HOME__/state/evidence/miniv-router-watchdog/events.jsonl"
TRANSITION = HOME / ".cache" / "miniv-router-transition.json"
TRANSITION_GRACE_S = 420
# DEPENDENT-UNITS-SUPERVISION-v1
DEPENDENT_UNITS = [
    # systemd --user units that may hold the GPU while the router must stay down (add your lanes), e.g.
    # "miniv-flash-next@example-chat-q4.service",
]


def _model_state(item: dict) -> str | None:
    status = item.get("status")
    return (status.get("value") if isinstance(status, dict) else status) or item.get("state")


def assess(health, models, service_age_s: float, maintenance: bool) -> str:
    if maintenance:
        return "maintenance"
    if health is None or health.get("status") != "ok":
        return "health_not_ok"
    if models is None:
        return "models_unavailable"
    items = models.get("data", [])
    if any(_model_state(item) == "loaded" for item in items):
        return "ok"
    if any(_model_state(item) in {"loading", "waiting", "unloading"} for item in items):
        return "model_transition"
    if service_age_s < 180:
        return "startup_grace"
    return "no_model_loaded"


def probe(path: str, timeout: float):
    try:
        with urllib.request.urlopen(f"{BASE}{path}", timeout=timeout) as response:
            return json.load(response)
    except Exception:
        return None


def service_age() -> float:
    try:
        pid = int(subprocess.check_output(
            ["systemctl", "--user", "show", "miniv-router.service", "-p", "MainPID", "--value"],
            text=True,
        ).strip())
        fields = Path(f"/proc/{pid}/stat").read_text().split()
        start_ticks = int(fields[21])
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        return max(0.0, uptime - start_ticks / os.sysconf(os.sysconf_names["SC_CLK_TCK"]))
    except Exception:
        return 999999.0


def append_event(payload: dict) -> None:
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    payload = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **payload}
    with EVENTS.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True) + "\n")


def content_smoke(timeout: float = 180.0) -> dict:
    marker = "WATCHDOG_ROUTER_OK"
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": f"Return exactly: {marker}"}],
        "temperature": 0,
        "max_tokens": 256,
        "stream": False,
    }
    request = urllib.request.Request(
        f"{BASE}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    content = (data["choices"][0]["message"].get("content") or "").strip()
    return {"exact": content == marker, "content": content[:100], "timings": data.get("timings")}


def recover(reason: str) -> int:
    subprocess.run(["systemctl", "--user", "restart", "miniv-router.service"], check=True)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        health = probe("/health", 2)
        models = probe("/v1/models", 4)
        if assess(health, models, service_age(), False) == "ok":
            smoke = content_smoke()
            append_event({"status": "recovered" if smoke["exact"] else "recovery_smoke_failed", "reason": reason, "smoke": smoke})
            return 0 if smoke["exact"] else 2
        time.sleep(2)
    append_event({"status": "recovery_timeout", "reason": reason})
    return 2


def service_active() -> bool:
    try:
        state = subprocess.check_output(
            ["systemctl", "--user", "show", "miniv-router.service", "-p", "ActiveState", "--value"],
            text=True,
        ).strip()
        return state == "active"
    except Exception:
        return False


def transition_elapsed(reason: str) -> float:
    now = time.time()
    try:
        data = json.loads(TRANSITION.read_text(encoding="utf-8"))
        started = float(data["started"])
    except Exception:
        started = now
        TRANSITION.parent.mkdir(parents=True, exist_ok=True)
        TRANSITION.write_text(json.dumps({"started": started, "reason": reason}) + "\n", encoding="utf-8")
        TRANSITION.chmod(0o600)
    return max(0.0, now - started)


def clear_transition() -> None:
    TRANSITION.unlink(missing_ok=True)


def _unit_state(unit: str) -> str:
    try:
        return subprocess.check_output(
            ["systemctl", "--user", "show", unit, "-p", "ActiveState", "--value"],
            text=True,
        ).strip()
    except Exception:
        return "unknown"


def _unit_enabled(unit: str) -> bool:
    try:
        out = subprocess.check_output(
            ["systemctl", "--user", "is-enabled", unit],
            text=True,
        ).strip()
        return out == "enabled"
    except Exception:
        return False


def ensure_dependents() -> list:
    actions = []
    for unit in DEPENDENT_UNITS:
        state = _unit_state(unit)
        if state == "active":
            continue
        if not _unit_enabled(unit):
            append_event({"status": "dependent_not_enabled", "unit": unit, "state": state})
            continue
        subprocess.run(["systemctl", "--user", "start", unit], check=False)
        new_state = _unit_state(unit)
        actions.append({"unit": unit, "was": state, "now": new_state})
        append_event({"status": "dependent_restarted", "unit": unit, "was": state, "now": new_state})
    return actions


def main() -> int:
    RUN_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with RUN_LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        maintenance = MAINTENANCE.exists()
        health = probe("/health", 2)
        models = probe("/v1/models", 4)
        reason = assess(health, models, service_age(), maintenance)
        if reason in {"ok", "maintenance", "startup_grace"}:
            if reason == "ok":
                clear_transition()
                ensure_dependents()
            append_event({"status": reason})
            return 0
        if service_active() and reason in {
            "health_not_ok", "models_unavailable", "model_transition", "no_model_loaded"
        }:
            elapsed = transition_elapsed(reason)
            if elapsed < TRANSITION_GRACE_S:
                append_event({"status": "transition_grace", "reason": reason, "elapsed_s": round(elapsed, 1)})
                return 0
        clear_transition()
        append_event({"status": "fault", "reason": reason})
        return recover(reason)


if __name__ == "__main__":
    raise SystemExit(main())
