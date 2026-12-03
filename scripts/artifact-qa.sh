#!/usr/bin/env bash
# artifact-qa.sh — functional bar for single-file HTML/Canvas/WebGL artifacts (authoritative headless QA).
# Loads the file in chrome-headless-shell, captures console/page errors from stderr (GLSL included), screenshots the
# canvas after a real-time wait and measures how much of the central region is NOT black. Calibrated 2026-12-02 against
# a known-good WebGL reference (100% non-black, 0 errors) vs artifacts that failed on the real GPU (~0.5%: HUD only).
# Why: `node --check` only proves syntax; 5/6 broken artifacts passed it. The headless console prints the exact GLSL/JS
# error line, which is what a coding agent needs to self-repair in the same session.
# 2026-12-03: default --min-nonblack raised 2.0 -> 10.0. UI chrome alone (HUD plus a centered error banner) measured
# 2.24% in the central region with a pure black canvas, so 2% let a banner pass as "rendered". Override per run.
#
#   scripts/artifact-qa.sh <file.html> [--gpu] [--min-nonblack 10.0] [--wait-ms 8000] [--out-dir DIR] [--json]
# exit 0 = PASS · 1 = FAIL · 2 = tool/usage error. Default renderer = SwiftShader (deterministic, no GPU contention);
# --gpu uses ANGLE/Vulkan — do not use it while a model lane holds the GPU. Requires chrome-headless-shell under
# ~/.cache/ms-playwright (Playwright's chromium headless shell) and python3 with Pillow.
set -uo pipefail
F=${1:?file.html}; shift || true
GPU=0; MIN=10.0; BUDGET=8000; OUT=""; JSON=0
while [ $# -gt 0 ]; do case "$1" in
  --gpu) GPU=1;; --min-nonblack) MIN=$2; shift;; --wait-ms|--budget-ms) BUDGET=$2; shift;; --out-dir) OUT=$2; shift;; --json) JSON=1;; *) echo "unknown arg $1"; exit 2;; esac; shift; done
[ -f "$F" ] || { echo "QA_ERROR: not a file: $F"; exit 2; }
F=$(readlink -f "$F")
CH=$(ls "$HOME"/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell 2>/dev/null | tail -1)
[ -x "$CH" ] || { echo "QA_ERROR: chrome-headless-shell not found under ~/.cache/ms-playwright"; exit 2; }
python3 -c "import PIL" 2>/dev/null || { echo "QA_ERROR: python3 PIL missing"; exit 2; }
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
python3 - "$OUT" "$F" "$MODE" "$RC" "$MIN" "$JSON" <<'EOF'
import json, re, sys
from PIL import Image
out, f, mode, rc, min_nb, js = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), float(sys.argv[5]), sys.argv[6] == "1"
err = re.compile(r"Uncaught|ERROR:|Error:|INVALID_OPERATION|INVALID_VALUE|INVALID_ENUM|CONTEXT_LOST_WEBGL|shader|Shader|is not defined|not a function|Cannot read", re.I)
lines = [l for l in open(f"{out}/stderr.txt", errors="replace") if "CONSOLE" in l]
errors = [l for l in lines if err.search(l.split('"', 2)[1] if l.count('"') >= 2 else l)]
sample = [re.sub(r"^\[[^\]]*\]\s*", "", l)[:220] for l in errors[:3]]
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
verdict = "PASS" if (nb is not None and not errors and nb >= min_nb) else "FAIL"
res = {"schema": "artifact-qa/v1", "file": f, "mode": mode, "chrome_rc": rc, "console_lines": len(lines), "console_errors": len(errors),
       "error_samples": sample, "screenshot": f"{out}/shot.png" if nb is not None else None, "size": size, "nonblack_center_pct": nb,
       "min_nonblack_pct": min_nb, "verdict": verdict, "out_dir": out}
json.dump(res, open(f"{out}/qa.json", "w"), indent=1)
if js: print(json.dumps(res))
else: print(f"{verdict}  nonblack_center={nb}% (min {min_nb}%)  console_errors={len(errors)}  mode={mode}  -> {out}/qa.json"); [print("   ", s) for s in sample]
sys.exit(0 if verdict == "PASS" else 1)
EOF
