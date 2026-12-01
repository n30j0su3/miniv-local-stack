#!/usr/bin/env bash
# Build the MiniV engine standalone: TurboQuant fork (pinned commit) + MiniV patch series.
# Used by scripts/install-common.sh (which inlines the same flags) and handy on its own:
#   engine/build.sh [dest-dir] [jobs] [backend]
#   backend: vulkan (default; official / measured on MiniV) | cuda (NVIDIA + CUDA toolkit) | cpu | metal (macOS, experimental)
# Output: <dest-dir>/build-<backend>/bin/llama-server (plus libggml*.so in the same dir — keep them together).
set -euo pipefail
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
DEST="${1:-$HOME/.local/share/miniv-stack/engine/src}"
JOBS="${2:-$(nproc 2>/dev/null || echo 4)}"
BACKEND="${3:-vulkan}"
case "$BACKEND" in vulkan|cuda|cpu|metal) ;; *) echo "unknown backend: $BACKEND (vulkan|cuda|cpu|metal)" >&2; exit 2;; esac
BUILD_DIR="build-$BACKEND"
FORK_URL="${MINIV_FORK_URL:-https://github.com/TheTom/llama-cpp-turboquant.git}"
FORK_REF="fca3093c9e6544476bbb2a139a25e17dd63627e1"

mkdir -p "$(dirname "$DEST")"
if [[ ! -d "$DEST/.git" ]]; then git clone "$FORK_URL" "$DEST"; fi
cd "$DEST"
git checkout -q --detach "$FORK_REF" 2>/dev/null || { git fetch -q origin && git checkout -q --detach "$FORK_REF"; }
if [[ ! -f .miniv-series-applied ]]; then
  git config user.name  >/dev/null 2>&1 || git config user.name  "MiniV Local Stack installer"
  git config user.email >/dev/null 2>&1 || git config user.email "installer@localhost"
  git am -q "$HERE"/patches/*.patch
  touch .miniv-series-applied
fi
echo "HEAD: $(git log --oneline -1)"

# Production flags (measured on the reference host): Vulkan ON, AVX family OFF (the Vulkan path carries the MoE
# work; the generic CPU kernels measured better here), native ON, no curl, embedded prebuilt web UI.
BASE="-DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON -DLLAMA_CURL=OFF -DLLAMA_BUILD_UI=ON -DLLAMA_USE_PREBUILT_UI=ON"
case "$BACKEND" in
  vulkan) FLAGS="-DGGML_VULKAN=ON -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_AVX512=OFF";;
  cuda)   FLAGS="-DGGML_CUDA=ON -DGGML_VULKAN=OFF";;
  metal)  FLAGS="-DGGML_METAL=ON";;
  cpu)    FLAGS="-DGGML_VULKAN=OFF";;
esac
cmake -S . -B "$BUILD_DIR" $BASE $FLAGS
cmake --build "$BUILD_DIR" --config Release -j "$JOBS"
"$BUILD_DIR/bin/llama-server" --version 2>&1 | head -n 1
echo "built: $DEST/$BUILD_DIR/bin/llama-server (backend: $BACKEND)"
