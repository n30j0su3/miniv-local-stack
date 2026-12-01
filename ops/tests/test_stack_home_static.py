#!/usr/bin/env python3
"""Static regression gates for ops/ui/miniv-stack-home.html: no CDN/remote URLs, escaping helper present, every data-action has a
handler, tag balance, and (when node is available) the inline script parses."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "ui/miniv-stack-home.html"


class StackHomeStaticTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = UI.read_text(encoding="utf-8")
        m = re.search(r"<script>(.*?)</script>", cls.html, re.S)
        cls.script = m.group(1) if m else ""

    def test_no_remote_resources(self):
        self.assertIsNone(re.search(r"""(src|href)=["']https?://""", self.html))
        self.assertNotIn("cdn.", self.html)
        self.assertNotIn("@import", self.html)
        self.assertNotIn("eval(", self.script)
        self.assertNotIn("new Function", self.script)
        self.assertNotIn("innerHTML=location", self.script)

    def test_escape_helper_used_for_every_innerhtml_template(self):
        self.assertIn("function esc(v)", self.script)
        # every innerHTML assignment must go through esc() for interpolated values: count esc( occurrences vs innerHTML
        self.assertGreaterEqual(self.script.count("esc("), 40)
        for m in re.finditer(r"\$\('[\w]+'\)\.innerHTML\s*=", self.script):
            start = m.end()
            chunk = self.script[start:start + 400]
            if "$('" in chunk and "esc(" not in chunk and "textContent" not in chunk:
                self.fail(f"innerHTML assignment without esc(): {chunk[:120]!r}")

    def test_every_data_action_has_handler(self):
        actions = set(re.findall(r'data-action="([a-z-]+)"', self.html))
        for a in actions:
            self.assertIn(f"a==='{a}'", self.script, f"unhandled data-action: {a}")

    def test_tag_balance(self):
        for tag in ("section", "script", "style", "table", "thead", "tbody", "select", "aside", "main", "nav"):
            o = len(re.findall(rf"<{tag}[\s>]", self.html))
            c = len(re.findall(rf"</{tag}>", self.html))
            self.assertEqual(o, c, tag)
        self.assertEqual(len(re.findall(r"<div[\s>]", self.html)), len(re.findall(r"</div>", self.html)))

    def test_meta_and_lang_toggle(self):
        self.assertIn('<meta name="robots" content="noindex,nofollow,noarchive">', self.html)
        self.assertIn("localStorage.getItem('miniv.lang')", self.script)
        self.assertIn("X-Miniv-Token", self.script)
        self.assertIn("/api/status", self.script)
        self.assertIn("/api/journal", self.script)
        self.assertIn("/api/control", self.script)

    def test_single_view_routing(self):
        """Nav regression (maintainer QA 2026-12-01: 'el nav no funciona'): one view visible at a time must be structural.
        Every section.view is hidden unless its id matches the hash view, and [hidden] beats any display rule."""
        self.assertIn("[hidden]{display:none!important}", self.html)
        sections = re.findall(r'<section class="view" id="(sec-[a-z]+)"', self.html)
        self.assertEqual(len(sections), 6)
        targets = re.findall(r'data-action="nav" data-target="([a-z]+)"', self.html)
        self.assertEqual(sorted("sec-" + t for t in set(targets)), sorted(sections))
        self.assertIn("s.hidden=s.id!=='sec-'+v", self.script)
        self.assertIn("window.addEventListener('hashchange',applyRoute)", self.script)
        hidden = re.findall(r'<section class="view" id="sec-[a-z]+"( hidden)?', self.html)
        self.assertEqual([h for h in hidden], [""] + [" hidden"] * 5, "only the panel view is visible by default")

    def test_nav_is_sticky_and_matches_views(self):
        """Maintainer QA (2026-12-01): the nav is navigation, so it must stay fixed while the content scrolls, and the
        keyboard range, the nav targets and VIEWS must describe the same six views (no dead keys, no orphan view)."""
        self.assertIn(".fkeys{position:sticky;top:0", self.html)
        views = re.search(r"var VIEWS=\[([^\]]+)\]", self.script).group(1)
        self.assertEqual(re.findall(r"'([a-z]+)'", views), ["panel", "router", "services", "journal", "host", "docs"])
        self.assertIn("+ev.key<=VIEWS.length", self.script)
        self.assertNotIn("sec-guards", self.html)

    def test_service_actions_are_gated_by_control(self):
        """Start/stop/restart buttons exist for every stack unit but are disabled unless control is ON (and the API
        rejects the call anyway); the router keeps its guarded restart path and the API never restarts itself."""
        self.assertIn("a==='svc'", self.script)
        self.assertIn("""data-action="svc" data-cmd="'""", self.script)
        self.assertIn("+(can?'':' disabled')", self.script)
        self.assertGreaterEqual(self.html.count('data-action="restart-router"'), 2)
        self.assertIn("miniv-health-api.service')return '<div class=\"acts\"><span class=\"dim\"", self.script)
        for cmd in ("start", "stop", "restart", "reset-failed"):
            self.assertIn(f"b('{cmd}'", self.script)

    def test_markdown_lite_escapes_text(self):
        """Runbooks/recipes are rendered with mdLite(): every text fragment goes through esc(); only tag names are emitted."""
        body = self.script[self.script.index("function mdLite("):self.script.index("function showMd(")]
        self.assertNotIn("innerHTML", body)
        self.assertGreaterEqual(body.count("esc("), 6)
        self.assertNotRegex(body, r"\+m\[2\](?!\s*;)|\+ln(?!\.)")  # raw text is never concatenated without esc()
        self.assertIn("safe: mdLite() escapes every text fragment", self.script)

    def test_alerts_come_before_metrics(self):
        """The operator's question is 'is my stack OK, and if not, what do I do?': alerts precede every KPI."""
        self.assertLess(self.html.index('id="alertsList"'), self.html.index('id="kRouter"'))

    def test_seven_segment_alphabet(self):
        """The LED counters render digits plus the words IDLE / UP / DOWN; every glyph must have a segment map."""
        for ch in "0123456789IDLEUP":
            self.assertRegex(self.script, rf"'{ch}':'[a-g]+'", f"no seven-segment map for {ch!r}")
        self.assertRegex(self.script, r"'-':'g'")

    def test_node_check_if_available(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(self.script)
            path = f.name
        cp = subprocess.run([node, "--check", path], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 0, cp.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
