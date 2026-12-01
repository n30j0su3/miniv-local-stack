#!/usr/bin/env python3
"""Tests for ops/bin/miniv-health-api.py — runs entirely against fixtures: fake systemctl/journalctl in a temp PATH,
a stub router on an ephemeral port, a temp prefix and an isolated HOME. Never touches the real stack or the real HOME."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
spec = importlib.util.spec_from_file_location("mha", REPO / "ops/bin/miniv-health-api.py")
mha = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mha)
mha.time.sleep = lambda s: None  # keep the two idle checks instant in tests

FAKE_SYSTEMCTL = r"""#!/usr/bin/env bash
echo "$@" >> "$FAKE_LOG"
case "$*" in
  *" show "*"-p ActiveState -p NRestarts -p ActiveEnterTimestamp")
    u="$3"
    # real systemctl orders the output alphabetically regardless of the -p order: emulate that
    echo "NRestarts=0"
    if [[ -e "$FAKE_STATE/active/$u" ]]; then echo "ActiveState=active"; else echo "ActiveState=inactive"; fi
    echo "ActiveEnterTimestamp=Tue 2026-12-01 10:00:00 UTC";;
  "list-timers"*) echo "n/a n/a n/a n/a miniv-router-healthcheck.timer miniv-router-healthcheck.service";;
  *" list-units "*)
    echo "miniv-router.service loaded active running MiniV llama.cpp router"
    echo "miniv-health-api.service loaded active running MiniV health API"
    echo "miniv-router-watchdog.timer loaded active waiting MiniV router watchdog"
    echo "miniv-daily-smoke.service loaded failed failed MiniV daily smoke"
    echo "miniv-lane@chat.service loaded active running MiniV lane chat"
    echo "ssh-agent.service loaded active running OpenSSH agent";;
  *"-p ExecStart --value") u="$3"; [[ "$u" == "miniv-router.service" ]] || exit 1
    echo "{ path=/tmp/u/.local/share/miniv-stack/bin/llama-server-miniv ; argv[]=/tmp/u/.local/share/miniv-stack/bin/llama-server-miniv --host 127.0.0.1 --port 9161 --models-preset /tmp/u/.local/share/miniv-stack/router/miniv-router-models.ini --cache-ram 4096 ; ignore_errors=no ; start_time=[n/a] }";;
  *"-p WorkingDirectory --value") u="$3"; [[ "$u" == "miniv-router.service" ]] || exit 1
    echo "/tmp/u/.local/share/miniv-stack/router";;
  *"--failed"*) [[ -f "$FAKE_STATE/failed" ]] && cat "$FAKE_STATE/failed"; exit 0;;
  *) exit 0;;
esac
"""
FAKE_JOURNALCTL = """#!/usr/bin/env bash
echo "2026-12-01T10:00:00+00:00 host systemd[1]: fake line for $3"
echo "2026-12-01T10:00:01+00:00 host systemd[1]: second fake line"
"""

METRICS = """# HELP llamacpp:prompt_tokens_total [counter]
# TYPE llamacpp:prompt_tokens_total counter
llamacpp:prompt_tokens_total 1234
llamacpp:prompt_tokens_seconds 512.5
llamacpp:predicted_tokens_total 998
llamacpp:predicted_tokens_seconds 48.0
llamacpp:requests_processing 0
llamacpp:requests_deferred 0
llamacpp:spec_decode_num_draft_tokens_total 100
llamacpp:spec_decode_num_accepted_tokens_total 80
llamacpp:spec_decode_num_accepted_tokens_per_pos{pos="1"} 7
"""


class StubRouter(BaseHTTPRequestHandler):
    def _j(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        st = self.server.state  # type: ignore[attr-defined]
        if not st["healthy"]:
            self._j({"error": "engine not ready"}, 503)
            return
        p = self.path.split("?")[0]
        if p == "/health":
            self._j({"status": "ok"})
        elif p == "/props":
            self._j({"role": "router", "build_info": "b10465-fca3093c", "model_alias": "default", "max_instances": 2})
        elif p == "/v1/models":
            status = {"value": "loaded" if st["loaded"] else "unloaded"}
            self._j({"object": "list", "data": [{"id": "architect-35b-q6", "object": "model", "owned_by": "miniv", "source": "router", "aliases": ["default", "architect"], "status": {"value": status["value"], "args": {"model": "/mnt/models/x.gguf"}}}]})
        elif p == "/slots":
            self._j([{"id": 0, "is_processing": st["busy"], "n_ctx": 131072, "speculative": True, "n_prompt_tokens": 10, "n_prompt_tokens_processed": 10, "n_prompt_tokens_cache": 5}])
        elif p == "/metrics":
            body = METRICS.replace("requests_processing 0", f"requests_processing {1 if st['busy'] else 0}").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._j({"error": "not found"}, 404)

    def log_message(self, *a):
        return


class HealthApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="miniv-api-test-"))
        cls.home = cls.tmp / "home"
        cls.prefix = cls.tmp / "prefix"
        cls.state = cls.tmp / "state"
        cls.log = cls.tmp / "systemctl.log"
        for d in ("home", "state/active", "prefix/bin", "prefix/ui", "prefix/docs", "prefix/router", "prefix/lanes/config", "prefix/state"):
            (cls.tmp / d).mkdir(parents=True, exist_ok=True)
        bindir = cls.tmp / "bin"
        bindir.mkdir()
        (bindir / "systemctl").write_text(FAKE_SYSTEMCTL)
        (bindir / "journalctl").write_text(FAKE_JOURNALCTL)
        for f in bindir.iterdir():
            f.chmod(0o755)
        os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"
        os.environ["FAKE_LOG"] = str(cls.log)
        os.environ["FAKE_STATE"] = str(cls.state)
        (cls.prefix / "ui/miniv-stack-home.html").write_text("<!doctype html><title>MiniV Stack Home</title>ok")
        (cls.prefix / "docs/operations.md").write_text("# operations\n")
        (cls.prefix / "recipes").mkdir(exist_ok=True)
        (cls.prefix / "recipes/default-35b-moe-q6.md").write_text("# recipe\n")
        (cls.prefix / "lanes/config/miniv-lanes.json").write_text(json.dumps({"lanes": [{"name": "chat"}, {"name": "pi-dev"}]}))
        (cls.prefix / "router/miniv-router-models.ini").write_text('[model:architect-35b-q6]\nmodel=__MINIV_MODELS_DIR__/architect-35b-q6.gguf\nalias=default\nctx-size=131072\ncache-type-k=q8_0\nspec-type=flash-next\n')
        (cls.prefix / "state/admin.token").write_text("tok-123\n")
        smoke = cls.prefix / "bin/miniv-router-smoke"
        smoke.write_text("#!/usr/bin/env bash\necho smoke-ok\n")
        smoke.chmod(0o755)
        (cls.prefix / "state/build-info.json").write_text(json.dumps({"backend": "vulkan", "build_dir": "build-vulkan"}))
        for u in ("miniv-router.service", "miniv-health-api.service"):
            (cls.state / "active" / u).write_text("")
        cls.router = ThreadingHTTPServer(("127.0.0.1", 0), StubRouter)
        cls.router.daemon_threads = True
        cls.router.state = {"busy": False, "loaded": True, "healthy": True}  # type: ignore[attr-defined]
        threading.Thread(target=cls.router.serve_forever, daemon=True).start()
        cls.router_url = f"http://127.0.0.1:{cls.router.server_address[1]}"
        cls.server = None

    @classmethod
    def tearDownClass(cls):
        if cls.server:
            cls.server.shutdown()
        cls.router.shutdown()

    def start(self, control: bool):
        if self.server:
            self.server.shutdown()
        env = {
            "MINIV_STACK_HOME": str(self.prefix), "MINIV_ROUTER_URL": self.router_url, "MINIV_HEALTH_PORT": "0",
            "MINIV_STACK_ALLOW_CONTROL": "1" if control else "0", "MINIV_MAINTENANCE_LOCK": str(self.tmp / "locks/maintenance.lock"),
            "MINIV_SELECTOR_LEASE": str(self.tmp / "locks/selector.lease"), "MINIV_LANES_CONFIG": str(self.prefix / "lanes/config/miniv-lanes.json"),
        }
        mha.APP = mha.App(env)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), mha.Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        return mha.APP

    def req(self, method, path, token=None, body=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if body is not None else {}
        if token:
            h["X-Miniv-Token"] = token
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    # ------------------------------------------------------------------ read-only
    def test_index_serves_ui(self):
        self.start(False)
        code, body = self.req("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"MiniV Stack Home", body)

    def test_status_shape_and_live_metrics(self):
        self.start(False)
        code, body = self.req("GET", "/api/status")
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual(d["status"], "ok")
        self.assertFalse(d["api"]["control"]["enabled"])
        m = d["router"]["models"][0]
        self.assertEqual(m["status"], "loaded")
        self.assertAlmostEqual(m["derived"]["decode_tps"], 48.0)
        self.assertAlmostEqual(m["derived"]["prefill_tps"], 512.5)
        self.assertAlmostEqual(m["derived"]["spec_accept"], 0.8)
        self.assertEqual(m["slots"][0]["n_ctx"], 131072)
        self.assertEqual(d["presets"][0]["name"], "architect-35b-q6")
        self.assertIn("<models>", d["presets"][0]["model_path"])
        self.assertNotIn("/home/", json.dumps(d["presets"]))
        units = [s["unit"] for s in d["services"]]
        self.assertIn("miniv-router.service", units)
        self.assertIn("miniv-lane@chat", units)
        self.assertEqual(d["services"][0]["active"], "active")
        self.assertTrue(d["guards"]["router_restart_safe"])
        self.assertEqual(d["host"]["build"]["backend"], "vulkan")

    def test_status_degraded_when_router_down(self):
        self.start(False)
        self.router.state["healthy"] = False  # type: ignore[attr-defined]
        try:
            code, body = self.req("GET", "/api/status")
            d = json.loads(body)
            self.assertEqual(d["status"], "degraded")
            self.assertFalse(d["router"]["ok"])
            self.assertTrue(d["router"]["error"])
        finally:
            self.router.state["healthy"] = True  # type: ignore[attr-defined]

    def test_failed_units_scoped_to_stack(self):
        self.start(False)
        f = self.state / "failed"
        f.write_text("hermes-memory-pipeline.service    loaded failed failed Hermes pipeline\n")
        try:
            d = json.loads(self.req("GET", "/api/status")[1])
            self.assertEqual(d["status"], "ok")  # a foreign host failure must not degrade the stack status
            self.assertEqual(d["failed"], [])
            self.assertEqual([r.split()[0] for r in d["other_failed"]], ["hermes-memory-pipeline.service"])
            self.assertEqual(json.loads(self.req("GET", "/health")[1])["status"], "ok")
            f.write_text("hermes-memory-pipeline.service    loaded failed failed Hermes pipeline\n"
                         "miniv-router-healthcheck.service loaded failed failed MiniV healthcheck\n")
            d = json.loads(self.req("GET", "/api/status")[1])
            self.assertEqual(d["status"], "degraded")  # a stack unit failure does
            self.assertEqual([r.split()[0] for r in d["failed"]], ["miniv-router-healthcheck.service"])
            self.assertEqual([r.split()[0] for r in d["other_failed"]], ["hermes-memory-pipeline.service"])
        finally:
            f.unlink(missing_ok=True)

    def test_presets_plain_sections_skip_global(self):
        self.start(False)
        ini = self.prefix / "router/miniv-router-models.ini"
        orig = ini.read_text()
        ini.write_text("[*]\nthreads = 7\n\n[default-35b-moe-q6]\nmodel=__MINIV_MODELS_DIR__/a.gguf\nalias=default\nctx-size=131072\n\n"
                       "[architect-35b-q6]\nmodel=/mnt/models/b.gguf\n")
        try:
            d = json.loads(self.req("GET", "/api/status")[1])
            self.assertEqual([p["name"] for p in d["presets"]], ["default-35b-moe-q6", "architect-35b-q6"])
            self.assertEqual(d["presets"][0]["alias"], "default")
            self.assertIn("<models>", d["presets"][0]["model_path"])
            self.assertEqual(d["presets"][0]["ctx"], "131072")
            self.assertEqual(d["presets"][1]["model_path"], "/mnt/models/b.gguf")
        finally:
            ini.write_text(orig)

    def test_health_compat_shape(self):
        self.start(False)
        code, body = self.req("GET", "/health")
        d = json.loads(body)
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["miniv-router"]["status"], "LIVE")
        self.assertEqual(d["miniv-lane@chat"]["status"], "DOWN")
        self.assertIn("_meta", d)

    def test_bind_defaults_loopback_and_env_override(self):
        self.assertEqual(mha.App(env={}).bind, "127.0.0.1")
        self.assertEqual(mha.App(env={"MINIV_HEALTH_BIND": "192.0.2.10"}).bind, "192.0.2.10")

    def test_journal_whitelist_and_bound(self):
        self.start(False)
        self.assertEqual(self.req("GET", "/api/journal?unit=../../etc/passwd")[0], 400)
        self.assertEqual(self.req("GET", "/api/journal?unit=sshd.service")[0], 400)
        code, body = self.req("GET", "/api/journal?unit=miniv-router.service&n=99999")
        d = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual(len(d["lines"]), 2)
        self.assertIn("fake line for miniv-router.service", d["lines"][0])

    def test_docs_list_fetch_and_traversal(self):
        self.start(False)
        code, body = self.req("GET", "/api/docs")
        items = json.loads(body)["docs"]
        self.assertEqual([i["name"] for i in items], ["operations.md", "default-35b-moe-q6.md"])
        self.assertEqual([i["group"] for i in items], ["runbook", "recipe"])
        code, body = self.req("GET", "/docs/operations.md")
        self.assertEqual((code, body), (200, b"# operations\n"))
        code, body = self.req("GET", "/docs/default-35b-moe-q6.md")  # recipes are served by the same safe route
        self.assertEqual((code, body), (200, b"# recipe\n"))
        self.assertEqual(self.req("GET", "/docs/..%2F..%2Fbin%2Fsystemctl")[0], 400)
        self.assertEqual(self.req("GET", "/docs/nope.md")[0], 404)
        # a name present in BOTH folders (README.md) is addressable by group; bare name = runbook first
        (mha.APP.recipes / "operations.md").write_text("# recipe ops\n")
        self.assertIn("# operations", self.req("GET", "/docs/operations.md")[1].decode())
        self.assertIn("# recipe ops", self.req("GET", "/docs/recipe/operations.md")[1].decode())
        self.assertEqual(self.req("GET", "/docs/bogus/operations.md")[0], 400)
        self.assertEqual(self.req("GET", "/docs/recipe/..%2F..%2Fbin%2Fx")[0], 400)

    # ------------------------------------------------------------------ control
    def test_control_disabled_403(self):
        self.start(False)
        code, body = self.req("POST", "/api/control", token="tok-123", body={"action": "start", "target": "lane:chat"})
        self.assertEqual(code, 403)
        self.assertIn("control disabled", json.loads(body)["error"])
        self.assertNotIn("start miniv-lane@chat", self.log.read_text() if self.log.exists() else "")

    def test_control_requires_token(self):
        self.start(True)
        self.assertEqual(self.req("POST", "/api/control", body={"action": "start", "target": "lane:chat"})[0], 401)
        self.assertEqual(self.req("POST", "/api/control", token="wrong", body={"action": "start", "target": "lane:chat"})[0], 401)
        self.assertEqual(self.req("POST", "/api/smoke")[0], 401)

    def test_lane_start_stop_unknown(self):
        self.start(True)
        code, body = self.req("POST", "/api/control", token="tok-123", body={"action": "start", "target": "lane:chat"})
        self.assertEqual(code, 200, body)
        self.assertTrue(json.loads(body)["ok"])
        self.assertIn("start miniv-lane@chat", self.log.read_text())
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "stop", "target": "lane:nope"})[0], 404)
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "explode", "target": "lane:chat"})[0], 400)
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "restart", "target": "service:miniv-health-api.service"})[0], 404)
        code, _ = self.req("POST", "/api/control", token="tok-123", body={"action": "restart", "target": "service:wiki-llm.service"})
        self.assertEqual(code, 200)

    def test_stack_units_allowlist_and_active_recipe(self):
        self.start(False)
        app = mha.APP
        units = {u["unit"] for u in app.stack_units()}
        self.assertIn("miniv-daily-smoke.service", units)
        self.assertIn("miniv-router-watchdog.timer", units)
        self.assertNotIn("ssh-agent.service", units)  # foreign units never appear
        allow = app.controllable_services()
        self.assertIn("miniv-daily-smoke.service", allow)
        self.assertIn("wiki-llm.service", allow)
        self.assertNotIn("miniv-router.service", allow)  # router: own guarded path
        self.assertNotIn("miniv-health-api.service", allow)  # the API never restarts itself
        self.assertNotIn("miniv-lane@chat.service", allow)  # lane templates use lane:<name>
        r = app.active_recipe()
        assert r is not None
        self.assertEqual(r["argv"][0], "/tmp/u/.local/share/miniv-stack/bin/llama-server-miniv")
        self.assertIn("--cache-ram", r["argv"])
        self.assertEqual(r["cwd"], "/tmp/u/.local/share/miniv-stack/router")
        code, body = self.req("GET", "/api/status")
        d = json.loads(body)
        self.assertEqual(d["control_units"], allow)
        self.assertEqual(d["recipe"]["argv"], r["argv"])
        self.assertTrue(any(u["unit"] == "miniv-daily-smoke.service" and u["active"] == "failed" for u in d["stack_units"]))

    def test_service_control_reset_failed_and_allowlist(self):
        self.start(True)
        code, body = self.req("POST", "/api/control", token="tok-123", body={"action": "reset-failed", "target": "service:miniv-daily-smoke.service"})
        self.assertEqual(code, 200, body)
        self.assertIn("reset-failed miniv-daily-smoke.service", self.log.read_text())
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "stop", "target": "service:miniv-router-watchdog.timer"})[0], 200)
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "stop", "target": "service:miniv-router.service"})[0], 404)
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "reset-failed", "target": "lane:chat"})[0], 400)
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "reset-failed", "target": "router"})[0], 400)
        self.assertNotIn("stop miniv-router.service", self.log.read_text())

    def test_router_restart_fail_closed_with_lock(self):
        self.start(True)
        app = mha.APP
        app.maintenance_lock.parent.mkdir(parents=True, exist_ok=True)
        app.maintenance_lock.write_text("")
        try:
            code, body = self.req("POST", "/api/control", token="tok-123", body={"action": "restart", "target": "router"})
            self.assertEqual(code, 409, body)
            self.assertIn("fail-closed", json.loads(body)["error"])
            self.assertNotIn("restart miniv-router.service", self.log.read_text())
        finally:
            app.maintenance_lock.unlink()

    def test_router_restart_fail_closed_with_lease_and_busy_slot(self):
        self.start(True)
        app = mha.APP
        app.selector_lease.parent.mkdir(parents=True, exist_ok=True)
        app.selector_lease.write_text("")
        try:
            self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "restart", "target": "router"})[0], 409)
        finally:
            app.selector_lease.unlink()
        self.router.state["busy"] = True  # type: ignore[attr-defined]
        try:
            code, body = self.req("POST", "/api/control", token="tok-123", body={"action": "restart", "target": "router"})
            self.assertEqual(code, 409, body)
            self.assertIn("processing", " ".join(json.loads(body)["reasons"]))
        finally:
            self.router.state["busy"] = False  # type: ignore[attr-defined]

    def test_router_restart_ok_when_idle_and_ready(self):
        self.start(True)
        code, body = self.req("POST", "/api/control", token="tok-123", body={"action": "restart", "target": "router"})
        self.assertEqual(code, 200, body)
        d = json.loads(body)
        self.assertTrue(d["ok"])
        self.assertIn("restart miniv-router.service", self.log.read_text())

    def test_router_restart_timeout_when_never_ready(self):
        self.start(True)
        mha.APP.restart_wait = 0  # never polls ready
        self.router.state["loaded"] = False  # type: ignore[attr-defined]
        try:
            code, body = self.req("POST", "/api/control", token="tok-123", body={"action": "restart", "target": "router"})
            self.assertEqual(code, 504, body)
            self.assertFalse(json.loads(body)["ok"])
        finally:
            self.router.state["loaded"] = True  # type: ignore[attr-defined]
            mha.APP.restart_wait = 240

    def test_smoke(self):
        self.start(True)
        code, body = self.req("POST", "/api/smoke", token="tok-123")
        self.assertEqual(code, 200, body)
        self.assertIn("smoke-ok", json.loads(body)["output"])
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"junk": 1})[0], 400)
        self.assertEqual(self.req("POST", "/api/control", token="tok-123", body={"action": "restart"})[0], 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
