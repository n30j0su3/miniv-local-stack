#!/usr/bin/env bash
# artifact-qa.sh — functional bar for single-file HTML/Canvas/WebGL artifacts (authoritative headless QA).
# Loads the file in chrome-headless-shell, captures console/page errors from stderr, screenshots the canvas and measures
# how much of the central canvas region is NOT black. Calibrated 2026-12-02: supernova-engine-3d.html (reference) = PASS
# (100% non-black, 0 errors) vs artifacts that failed on the real GPU (~0.5%: HUD only).
# 2026-12-03: default --min-nonblack 2.0 -> 10.0. UI chrome alone (HUD + a centered error banner) measured 2.24% in the
# central region with a pure black canvas (27b-v31 round 2); 2% let a banner pass as "rendered". Override with --min-nonblack.
# 2026-12-03 (2): pixels alone are not enough. A LARGE boot-failure card ("WEBGL2 NO DISPONIBLE ... GLSL ERROR: 0:8: 'uAtt' :
# undeclared identifier", canvas hidden at its default 300x150) measured 58.61% non-black and PASSED (flash-fast round 2b):
# the longer the error text, the more "non-black". A second pass (same wait, same flags) reads the text the user actually
# sees (document.body.innerText + title, over CDP via scripts/artifact-qa-dom.mjs); any visible failure banner fails the
# artifact regardless of the pixel figure, and a missing probe result is QA_ERROR (fail-closed). innerText is used on purpose:
# a --dump-dom parse cannot see computed styles and mistook a CSS-hidden error template for a visible one (expert-cache).
# 2026-12-03 (3), after the human QA of the only PASS ("renders but does not work, sliders dead, console error"):
#   a) exceptions: the stderr capture prints sync script errors but NOT uncaught exceptions born in timers; the CDP pass now
#      enables Runtime+Log before navigation and any uncaught exception / console.error / log error fails the artifact.
#   b) motion: two full-page captures 1.2 s apart must differ; a page that draws one frame and dies is byte-identical
#      (--allow-static opts out for genuinely static documents).
#   c) debug scaffolding: edit anchors (@@NAME@@), SELFTEST/DEBUG_PROBE probes or DBG.on = true left in the source fail the
#      artifact (--allow-debug opts out). The round-2b PASS shipped a "temporal" self-test that throws 1.2 s after load.
# 2026-12-03 (3.1): --require-stats for simulations that expose telemetry: `window.__stats` must exist and CHANGE between two
#   reads (a CSS animation satisfies `motion` while the simulation itself is frozen; one extra read 3 s later before verdict,
#   because a software renderer can take longer than 1.2 s per frame), and an interaction smoke moves every range input and
#   clicks up to two buttons (nova/reset/reiniciar): any NEW exception or console error afterwards fails the artifact.
# 2026-12-03 (3.2), after the round-3 flash-fast session timed out with ONE blind QA iteration: the GLSL compiler writes its
#   messages to stderr as `ERROR: <line>:<col>: ...` (NOT as console messages), so the verdict line showed three identical
#   "getUniformLocation: program not linked" samples and hid the cause (a vec2 assigned to a vec3 in the background shader);
#   and the page's own error overlay ("ERROR DE SOMBRA - No se pudo enlazar el programa grafico.") matched no banner pattern.
#   a) glsl_errors: compiler messages from stderr, deduped, printed FIRST in the verdict line and stored in qa.json (any one
#      fails the artifact, even in a shader that is never used).
#   b) error_classes: console errors deduped by message WITH counts (classes, not N identical samples).
#   c) the banner scan also matches overlay wordings seen in the wild (no se pudo enlazar/compilar, ERROR DE SOMBRA/SHADER).
# Schema artifact-qa/v3.2 (superset of the v3.1 keys).
#
#   scripts/artifact-qa.sh <file.html> [--gpu] [--min-nonblack 10.0] [--wait-ms 8000] [--allow-static] [--allow-debug] [--require-stats] [--out-dir DIR] [--json]
# exit 0 = PASS · 1 = FAIL · 2 = tool/usage error. Default renderer = SwiftShader (deterministic, no GPU contention);
# --gpu uses ANGLE/Vulkan — do not use it while a model lane holds the GPU.
# Needs chrome-headless-shell under ~/.cache/ms-playwright, python3 with Pillow and Node >= 22 (built-in WebSocket).
set -uo pipefail
F=${1:?file.html}; shift || true
GPU=0; MIN=10.0; BUDGET=8000; OUT=""; JSON=0; STATIC=0; DEBUG=0; RSTATS=0
while [ $# -gt 0 ]; do case "$1" in
  --gpu) GPU=1;; --min-nonblack) MIN=$2; shift;; --wait-ms|--budget-ms) BUDGET=$2; shift;; --allow-static) STATIC=1;; --allow-debug) DEBUG=1;;
  --require-stats) RSTATS=1;; --out-dir) OUT=$2; shift;; --json) JSON=1;; *) echo "unknown arg $1"; exit 2;; esac; shift; done
[ -f "$F" ] || { echo "QA_ERROR: not a file: $F"; exit 2; }
F=$(readlink -f "$F")
CH=$(ls "$HOME"/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell 2>/dev/null | tail -1)
[ -x "$CH" ] || { echo "QA_ERROR: chrome-headless-shell not found under ~/.cache/ms-playwright"; exit 2; }
python3 -c "import PIL" 2>/dev/null || { echo "QA_ERROR: python3 PIL missing"; exit 2; }
NODE=$(command -v node 2>/dev/null || true)
[ -x "$NODE" ] || { echo "QA_ERROR: node not found on PATH (scripts/artifact-qa-dom.mjs needs Node >= 22)"; exit 2; }
DOMPROBE="$(dirname "$(readlink -f "$0")")/artifact-qa-dom.mjs"
[ -f "$DOMPROBE" ] || { echo "QA_ERROR: artifact-qa-dom.mjs not found next to this script"; exit 2; }
SHA=$(sha256sum "$F" | cut -c1-12); TS=$(date -u +%Y%m%dT%H%M%SZ)
[ -z "$OUT" ] && OUT="$HOME/.cache/miniv-artifact-qa/$SHA-$TS"; mkdir -p "$OUT"
if [ "$GPU" = 1 ]; then FLAGS="--use-gl=angle --use-angle=vulkan --enable-features=Vulkan,VulkanFromANGLE,DefaultANGLEVulkan --ignore-gpu-blocklist"; MODE=vulkan
else FLAGS="--use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader --ignore-gpu-blocklist"; MODE=swiftshader; fi
# Real-time wait (--timeout) instead of --virtual-time-budget: a heavy rAF loop under SwiftShader starves virtual time
# and Chrome never reaches the capture (observed 2026-12-02: rc 124 after 150 s with a 150k-particle sim). --timeout=8000
# captures after 8 s of wall-clock rendering (~11 s total) for both the reference and heavy sims.
timeout 150 "$CH" --headless=new --no-sandbox --disable-gpu-sandbox --window-size=1280,720 --hide-scrollbars \
  --timeout="$BUDGET" $FLAGS --enable-logging=stderr --v=0 --screenshot="$OUT/shot.png" "file://$F" \
  > "$OUT/stdout.txt" 2> "$OUT/stderr.txt"; RC=$?
# Second pass: the text the page SHOWS after the same wait, the exceptions/console errors, whether the page moves and (with
# --require-stats) whether the simulation's own telemetry advances and survives an interaction (see header).
QA_REQUIRE_STATS=$RSTATS timeout 100 "$NODE" "$DOMPROBE" "$CH" "$F" "$BUDGET" $FLAGS > "$OUT/dom-text.json" 2> "$OUT/dom-stderr.txt"; DRC=$?
python3 - "$OUT" "$F" "$MODE" "$RC" "$DRC" "$MIN" "$JSON" "$STATIC" "$DEBUG" "$RSTATS" <<'EOF'
import json, re, sys
from PIL import Image
out, f, mode, rc, drc, min_nb, js = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), float(sys.argv[6]), sys.argv[7] == "1"
allow_static, allow_debug, require_stats = sys.argv[8] == "1", sys.argv[9] == "1", sys.argv[10] == "1"
err = re.compile(r"Uncaught|ERROR:|Error:|INVALID_OPERATION|INVALID_VALUE|INVALID_ENUM|CONTEXT_LOST_WEBGL|shader|Shader|is not defined|not a function|Cannot read", re.I)
lines = [l for l in open(f"{out}/stderr.txt", errors="replace") if "CONSOLE" in l]
errors = [l for l in lines if err.search(l.split('"', 2)[1] if l.count('"') >= 2 else l)]
sample = [re.sub(r"^\[[^\]]*\]\s*", "", l)[:220] for l in errors[:3]]
# v3.2 a) GLSL compiler messages: Chrome prints them to stderr as `ERROR: <line>:<col>: <msg>`; they are NOT console messages.
GLSL = re.compile(r"ERROR:\s*(\d+:\d+):\s*(.*)")
glsl = []
for l in open(f"{out}/stderr.txt", errors="replace"):
    if "CONSOLE" in l: continue
    m = GLSL.search(l)
    if m:
        t = re.sub(r"\s+", " ", m.group(1) + ": " + m.group(2)).strip()[:220]
        if t not in glsl: glsl.append(t)
        if len(glsl) >= 6: break
# v3.2 b) console error CLASSES with counts (deduped by message), not N identical samples.
def cls(l):
    m = re.search(r'\]\s*"(.*)", source:', l)
    return re.sub(r"\s+", " ", (m.group(1) if m else re.sub(r"^\[[^\]]*\]\s*", "", l))).strip()[:200]
cnt = {}
for l in errors: c = cls(l); cnt[c] = cnt.get(c, 0) + 1
classes = [{"count": n, "text": c} for c, n in sorted(cnt.items(), key=lambda kv: -kv[1])]
sample = glsl + ["x%d %s" % (d["count"], d["text"]) for d in classes[:4]]
nb = None; size = None
try:
    im = Image.open(f"{out}/shot.png").convert("RGB"); w, h = im.size; px = im.load(); size = f"{w}x{h}"
    n = t = 0
    for y in range(int(h * .25), int(h * .75), 3):
        for x in range(int(w * .25), int(w * .75), 3):
            r, g, b = px[x, y]; t += 1; n += (r + g + b > 30)
    nb = round(100.0 * n / t, 2)
except Exception as e:
    sample.append(f"screenshot analysis failed: {e}")
# Visible failure banners: searched ONLY in the text the user sees (title + body.innerText), never in scripts or hidden nodes.
BOOT = re.compile(r"no disponible|no se pudo inicializar|no se pudo (?:enlazar|compilar)|GLSL ERROR|Shader Error|ERROR: \d+:\d+:|\bBOOTFAIL\b|\bERROR DE (?:SOMBRA|SHADER|WEBGL)\b|\bSHADER (?:COMPILE |LINK )?(?:ERROR|FAILED)\b|shader (?:compilation|linking|compile|link) (?:error|failed)|Uncaught (?:TypeError|ReferenceError|SyntaxError|RangeError)|WebGL2? (?:is )?not (?:available|supported)|CONTEXT_LOST", re.I)
boot, dom_status, dom_bytes, title = [], "unavailable", 0, None
exc, motion, st, inter = [], None, None, None
try:
    dom = json.load(open(f"{out}/dom-text.json"))
    if dom.get("ok"):
        title = dom.get("title")
        visible = " ".join(((dom.get("title") or "") + " " + (dom.get("text") or "")).split()); dom_bytes = len(visible)
        for m in BOOT.finditer(visible):
            boot.append(visible[max(0, m.start() - 60):m.end() + 100])
            if len(boot) >= 3: break
        exc = [f"{e.get('kind')}: {e.get('text')}" + (f" (line {e['line']})" if e.get("line", 0) > 0 else "") for e in dom.get("errors", [])[:6]]
        motion = dom.get("motion")
        dom_status = "ok"
    else:
        sample.append(f"dom probe failed: {dom.get('error')}")
except Exception as e:
    sample.append(f"dom probe output unreadable: {e}")
# Debug scaffolding left in the source (edit anchors, self-test probes, forced debug switches).
DBG = re.compile(r"/\*\s*@@[A-Z_]+@@|SELFTEST|DEBUG_PROBE|DBG\.on\s*=\s*true|\bDEBUG\s*=\s*\{\s*on:\s*true")
try:
    src = open(f, errors="replace").read()
    dbg = sorted(set(m.group(0).strip() for m in DBG.finditer(src)))[:8]
except Exception as e:
    dbg = []; sample.append(f"source scan failed: {e}")
reasons = []
if nb is None: reasons.append("no screenshot")
elif nb < min_nb: reasons.append(f"non-black {nb}% < {min_nb}%")
if errors: reasons.append(f"{len(errors)} console error(s) from stderr")
if glsl: reasons.append(f"{len(glsl)} GLSL compiler error(s)")
if boot: reasons.append("visible failure banner")
if exc: reasons.append(f"{dom.get('errorCount', len(exc))} uncaught exception(s)/console error(s)")
if motion is not None and not motion.get("changed") and not allow_static: reasons.append("static page (two captures identical)")
if dbg and not allow_debug: reasons.append("debug scaffolding in source")
stats_state = "n/a"
if require_stats:
    st, inter = (dom.get("stats") if dom.get("ok") else None), (dom.get("interaction") if dom.get("ok") else None)
    if st is None:
        dom_status = "error"; reasons.append("stats probe missing")
    else:
        if not st.get("present"):
            stats_state = "missing"; reasons.append("window.__stats missing")
        elif not st.get("alive"):
            stats_state = "frozen"; reasons.append("simulation state frozen (__stats identical)")
        else:
            stats_state = "alive"
    if inter and inter.get("newErrors"):
        reasons.append(f"{inter['newErrors']} exception(s)/console error(s) after interaction")
    if inter and inter.get("jsErrors"):
        reasons.append("interaction script error: " + str(inter["jsErrors"][0])[:80])
if dom_status != "ok": verdict = "QA_ERROR"
else: verdict = "PASS" if not reasons else "FAIL"
res = {"schema": "artifact-qa/v3.2", "file": f, "mode": mode, "chrome_rc": rc, "console_lines": len(lines), "console_errors": len(errors),
       "error_samples": sample, "glsl_errors": glsl, "error_classes": classes[:8], "screenshot": f"{out}/shot.png" if nb is not None else None, "size": size, "nonblack_center_pct": nb,
       "min_nonblack_pct": min_nb, "verdict": verdict, "fail_reasons": reasons, "dom_probe": dom_status, "dom_rc": drc, "visible_text_chars": dom_bytes,
       "page_title": title, "boot_banner": boot, "exceptions": exc, "motion": motion, "debug_markers": dbg,
       "allow_static": bool(allow_static), "allow_debug": bool(allow_debug), "require_stats": bool(require_stats), "stats": st, "stats_state": stats_state,
       "interaction": inter, "out_dir": out}
json.dump(res, open(f"{out}/qa.json", "w"), indent=1)
if js: print(json.dumps(res))
else:
    print(f"{verdict}  nonblack_center={nb}% (min {min_nb}%)  console_errors={len(errors)}  exceptions={len(exc)}  boot_banner={len(boot)}  "
          f"motion={'yes' if (motion or {}).get('changed') else 'no'}  debug_markers={len(dbg)}  stats={stats_state}  dom_probe={dom_status}  mode={mode}  -> {out}/qa.json")
    [print("   ", s) for s in sample + ["EXC: " + x for x in exc] + ["BOOT: " + b for b in boot] + (["FAIL: " + "; ".join(reasons)] if reasons else [])]
sys.exit(0 if verdict == "PASS" else (2 if verdict == "QA_ERROR" else 1))
EOF
