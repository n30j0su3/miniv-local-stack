#!/usr/bin/env python3
"""Owner-local MiniV health API consumed by Stack Home v5."""
from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DOCKER_SERVICES = (
    )
SYSTEMD_SERVICES = {
    "miniv-router": "miniv-router.service",
    "local-librarian-mcp": "local-librarian-mcp.service",
    "local-librarian-bridge": "local-librarian-bridge.service",
    "wiki-llm-miniv": "wiki-llm-miniv.service",
}
HTTP_PROBES = {
    "miniv-router": "http://127.0.0.1:9161/health",
    "wiki-llm-miniv": "http://127.0.0.1:9120/",
}


def run(args: list[str], timeout: int = 5) -> tuple[int, str]:
    try:
        cp = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return cp.returncode, (cp.stdout or cp.stderr).strip()
    except Exception as exc:  # surfaced as bounded diagnostic, never crashes API
        return 255, f"{type(exc).__name__}: {exc}"


def probe(url: str) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json,text/html;q=0.8"})
        with urllib.request.urlopen(req, timeout=4) as response:
            return 200 <= response.status < 400, f"HTTP {response.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def collect() -> dict[str, object]:
    result: dict[str, object] = {}
    for name in DOCKER_SERVICES:
        code, details = run(["docker", "ps", "--filter", f"name={name}", "--format", "{{.Status}}"])
        result[name] = {"status": "LIVE" if code == 0 and details.startswith("Up") else "DOWN", "details": details}

    for name, unit in SYSTEMD_SERVICES.items():
        code, active = run(["systemctl", "--user", "is-active", unit])
        live = code == 0 and active == "active"
        details = f"systemd={active or 'unknown'}"
        if live and name in HTTP_PROBES:
            http_ok, http_details = probe(HTTP_PROBES[name])
            live = live and http_ok
            details += f" · {http_details}"
        result[name] = {"status": "LIVE" if live else "DOWN", "details": details}

    code, failed = run(["systemctl", "--user", "--failed", "--no-legend", "--plain"])
    failed_rows = [line.strip() for line in failed.splitlines() if line.strip()]
    result["_meta"] = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "failed_units": len(failed_rows) if code in (0, 1) else None,
        "failed_unit_rows": failed_rows[:20],
    }
    return result


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.rstrip("/") != "/health":
            self.send_error(404)
            return
        body = json.dumps(collect(), indent=2, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8788), HealthHandler)
    server.serve_forever()
