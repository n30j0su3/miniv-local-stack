#!/usr/bin/env python3
"""Pre-publish gate: fail if the public tree contains private paths, hostnames, IPs, credentials or internal names.

The public brand (FreakingJSON) is allowed; private project/client names are not.

    python3 scripts/verify-sanitized.py [repo-dir]
Exit 0 = clean. Exit 1 = leaks (listed). Patterns live here so the gate is reviewable in the repo itself.
"""
import re, sys
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
SKIP_DIRS = {".git", "node_modules", "__pycache__", "site", ".venv"}
TEXT_EXT = {".py", ".sh", ".ps1", ".cmd", ".service", ".timer", ".conf", ".ini", ".json", ".ts", ".md", ".txt",
            ".yml", ".yaml", ".jinja", ".patch", ".example"}

# name → regex (case-insensitive)
PATTERNS = {
    "private_home_path": r"/home/(?!__HOME__)[a-z0-9_]+/",
    "lan_ip": r"\b(?:10|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b",
    "hostname": r"\b[a-z0-9]+-(?:CORSAIR|WORKSTATION|AI)-[A-Z0-9-]+\b",
    # private projects/clients stay blocked; the FreakingJSON brand is public (freakingjson.com) and allowed since 0.4.1
    "internal_name": r"\b(?:pithagoras|maaji|qwopus|jackrong|postiz|qwen-agentworld)\b",
    "private_codename": r"\bN30\b|escalate_n30|\"n30\"",
    "email_private_domain": r"@[a-z0-9.-]*\.local\b|@freakingjson",
    "secret_token": r"(?i)\b(?:sk|pk|ghp|gho|xox[bp]|hf)_[A-Za-z0-9]{16,}\b|\bAKIA[0-9A-Z]{16}\b",
    "secret_assignment": r"(?i)\b(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"\s]{8,}['\"]",
    "private_url": r"https?://(?!127\.)(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?::\d+)?/",
}
RX = {k: re.compile(v) for k, v in PATTERNS.items()}
SKIP_FILES = {"verify-sanitized.py"}  # this gate carries the patterns themselves


def main() -> int:
    leaks = []
    n = 0
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file() or any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.suffix not in TEXT_EXT and p.name not in {"miniv-model", "local-librarian-mcp", "llama-server-miniv"}:
            continue
        if p.name in SKIP_FILES:
            continue
        try:
            text = p.read_text(errors="replace")
        except OSError:
            continue
        n += 1
        for i, line in enumerate(text.splitlines(), 1):
            for name, rx in RX.items():
                if rx.search(line):
                    leaks.append(f"{p.relative_to(ROOT)}:{i}: {name}: {line.strip()[:140]}")
    print(f"scanned {n} text files under {ROOT}")
    if leaks:
        print(f"FAIL: {len(leaks)} leak(s)")
        print("\n".join(leaks[:80]))
        return 1
    print("OK: no private paths, hosts, IPs, credentials or internal names found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
