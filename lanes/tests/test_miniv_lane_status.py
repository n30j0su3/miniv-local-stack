#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import sys
import unittest
import importlib.util
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # lanes/
CONFIG_DIR = ROOT / "config"


def load_source(name: str, path: Path):
    spec = importlib.util.spec_from_loader(name, SourceFileLoader(name, str(path)))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
        else:
            self.send_response(404)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_args):
        pass


class TestLaneStatus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = ROOT / "output/miniv-lanes/bin/miniv-lane-status"
        if not cls.path.is_file():
            cls.path = ROOT / "bin" / "miniv-lane-status"
        cls.mod = load_source("v3_lane_status", cls.path)
        registry = CONFIG_DIR / "miniv-lanes.json"
        if not registry.is_file():
            registry = CONFIG_DIR / "miniv-lanes.example.json"
        cls.registry = json.loads(registry.read_text())

    def test_required_surface(self):
        for name in ("classify_lane", "detect_seriality_violation", "is_large_lane", "probe_health", "fetch_router_models"):
            self.assertTrue(hasattr(self.mod, name), name)

    def test_all_registry_entries_classify(self):
        self.assertGreaterEqual(len(self.registry["lanes"]), 1)
        for lane in self.registry["lanes"]:
            out = self.mod.classify_lane(lane, {}, health_result=None)
            self.assertIn(out["status"], {"UNKNOWN", "REGISTRY_ONLY", "AVAILABLE_UNLOADED", "LOADED", "DIRECT_UP", "DOWN"})

    def test_unknown_direct_is_not_up(self):
        lane = {"name": "x-35b", "host": "127.0.0.1", "port": 65534, "model_path": "/tmp/x"}
        self.assertEqual(self.mod.classify_lane(lane, {}, health_result=None)["status"], "UNKNOWN")
        self.assertEqual(self.mod.classify_lane(lane, {}, health_result=False)["status"], "DOWN")
        self.assertEqual(self.mod.classify_lane(lane, {}, health_result=True)["status"], "DIRECT_UP")

    def test_seriality_only_large(self):
        self.assertFalse(self.mod.detect_seriality_violation({"fast-code-9b-q6": "loaded", "example-9b-q8": "loaded"}))
        self.assertTrue(self.mod.detect_seriality_violation({"architect-35b-q6": "loaded", "reasoning-27b-q6": "loaded"}))

    def test_registry_only_aliases_do_not_keyerror(self):
        # lanes without host:port are router aliases (no lane process of their own) — classification must not KeyError
        aliases = [lane for lane in self.registry["lanes"] if not lane.get("host")]
        for lane in aliases:
            out = self.mod.classify_lane(lane, {lane["name"]: "unloaded"}, health_result=None)
            self.assertIn(out["status"], {"REGISTRY_ONLY", "AVAILABLE_UNLOADED"})

    def test_check_health_cli_is_real(self):
        server = HTTPServer(("127.0.0.1", 0), _HealthHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as raw:
                cfg = Path(raw) / "lanes.json"
                cfg.write_text(json.dumps({"lanes": [{"name": "probe-9b", "host": "127.0.0.1", "port": server.server_port, "model_path": "/tmp/x"}]}))
                base = [sys.executable, "-B", str(self.path), "--json", "--config", str(cfg), "--router-url", "http://127.0.0.1:1/v1/models"]
                default_probe = subprocess.run(base, capture_output=True, text=True)
                explicit_probe = subprocess.run(base + ["--check-health"], capture_output=True, text=True)
                self.assertEqual(default_probe.returncode, 0)
                self.assertEqual(explicit_probe.returncode, 0)
                self.assertEqual(json.loads(default_probe.stdout)["lanes"][0]["status"], "DIRECT_UP")
                self.assertEqual(json.loads(explicit_probe.stdout)["lanes"][0]["status"], "DIRECT_UP")
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()

    def test_direct_small_model_allow_two_loaded(self):
        states = {"fast-code-9b-q6": "loaded", "example-9b-q8": "loaded"}
        self.assertFalse(self.mod.detect_seriality_violation(states))

    def test_no_check_health_flag_skips_probe(self):
        server = HTTPServer(("127.0.0.1", 0), _HealthHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as raw:
                cfg = Path(raw) / "lanes.json"
                cfg.write_text(json.dumps({"lanes": [{"name": "probe-9b", "host": "127.0.0.1", "port": server.server_port, "model_path": "/tmp/x"}]}))
                base = [sys.executable, "-B", str(self.path), "--json", "--config", str(cfg), "--router-url", "http://127.0.0.1:1/v1/models", "--no-check-health"]
                out = subprocess.run(base, capture_output=True, text=True)
                self.assertEqual(out.returncode, 0)
                self.assertEqual(json.loads(out.stdout)["lanes"][0]["status"], "UNKNOWN")
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()


    def test_default_config_is_script_relative(self):
        source = self.path.read_text()
        self.assertIn("Path(__file__)", source)
        self.assertIn("config", source)
        self.assertNotIn('default="input/miniv-lanes/config/miniv-lanes.json"', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
