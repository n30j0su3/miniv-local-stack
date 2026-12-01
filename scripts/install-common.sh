#!/usr/bin/env bash
# MiniV Local Stack installer — Linux / macOS. Invoked by ./install.sh (bootstrap) or directly from a clone.
#
# What it does (each step is printed and can be skipped):
#   1. OS/distro detection + build dependencies (apt/dnf/pacman/zypper/brew) unless --no-deps
#   2. Engine: clone TheTom/llama-cpp-turboquant at the pinned commit, apply the MiniV patch series, build Vulkan
#   3. Files: router presets, on-demand lanes, ops scripts, systemd --user units (paths rendered for this host)
#   4. Start: enable the router + healthcheck/watchdog timers, wait for /health, run the smoke
#   5. Optional: --lanes (on-demand lane class), --wiki-llm, --librarian
set -euo pipefail

REPO_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
PREFIX="$HOME/.local/share/miniv-stack"
MODELS_DIR="$HOME/models/gguf"
DO_BUILD=1; DO_START=1; DO_DEPS=1; DO_ENGINE=1; WITH_LANES=0; WITH_WIKI=0; WITH_LIBRARIAN=0; DRY_RUN=0
BACKEND="auto"; JOBS="$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)"; EXTRA_CMAKE=""
FORK_URL="https://github.com/TheTom/llama-cpp-turboquant.git"
FORK_REF="fca3093c9e6544476bbb2a139a25e17dd63627e1"
ROUTER_URL="http://127.0.0.1:9161"
TS="$(date -u +%Y%m%dT%H%M%SZ)"

log()  { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[err ] %s\033[0m\n' "$*" >&2; exit 1; }

usage() {
  cat <<EOF
MiniV Local Stack installer

Usage: install.sh [options]

  --prefix DIR        install root (default: $PREFIX)
  --models-dir DIR    where your GGUF files live (default: $MODELS_DIR)
  --no-build          skip building the engine (use an existing $PREFIX/engine/src/build-* tree)
  --no-engine         control-plane only (Command Center / Health API QA or an existing router): skip the engine binary check; implies --no-build
  --no-deps           do not try to install build dependencies
  --no-start          install files/units but do not enable or start anything
  --backend NAME      auto (default: detect hardware and recommend) | vulkan (official, measured on MiniV) | cuda (NVIDIA + CUDA toolkit) | metal (macOS, experimental) | cpu
  --jobs N            parallel build jobs (default: $JOBS)
  --cmake-args "..."  extra cmake arguments
  --lanes             also install the on-demand lane class (miniv-flash-next@, exclusive GPU custody)
  --wiki-llm          also install Wiki-LLM (MkDocs site on http://127.0.0.1:9120)
  --librarian         also install the Local Librarian MCP launcher (needs the local_librarian plugin)
  --dry-run           print the plan and exit without changing anything
  -h, --help          this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2;;
    --models-dir) MODELS_DIR="$2"; shift 2;;
    --no-build) DO_BUILD=0; shift;;
    --no-engine) DO_ENGINE=0; DO_BUILD=0; shift;;
    --no-deps) DO_DEPS=0; shift;;
    --no-start) DO_START=0; shift;;
    --backend) BACKEND="$2"; shift 2;;
    --jobs) JOBS="$2"; shift 2;;
    --cmake-args) EXTRA_CMAKE="$2"; shift 2;;
    --lanes) WITH_LANES=1; shift;;
    --wiki-llm) WITH_WIKI=1; shift;;
    --librarian) WITH_LIBRARIAN=1; shift;;
    --dry-run) DRY_RUN=1; shift;;
    -h|--help) usage; exit 0;;
    *) die "unknown option: $1 (see --help)";;
  esac
done

# ---------------------------------------------------------------- detection
OS="$(uname -s)"; ARCH="$(uname -m)"
DISTRO=""
if [[ "$OS" == "Linux" ]] && [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  DISTRO="$(. /etc/os-release && echo "${ID:-unknown}")"
fi
[[ "$ARCH" == "x86_64" || "$ARCH" == "aarch64" || "$ARCH" == "arm64" ]] || warn "untested architecture: $ARCH"
# ---------------------------------------------------------------- hardware detection -> build recommendation (read-only)
DETECT_JSON=""
if [[ "$BACKEND" == "auto" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    DETECT_JSON="$(python3 "$REPO_DIR/scripts/detect_hardware.py" --json 2>/dev/null || true)"
  fi
  if [[ -n "$DETECT_JSON" ]]; then
    BACKEND="$(printf '%s' "$DETECT_JSON" | python3 -c 'import json,sys;print(json.load(sys.stdin)["recommend"]["backend"])' 2>/dev/null || true)"
  fi
  if [[ -z "$BACKEND" ]]; then
    warn "hardware detection unavailable — defaulting to vulkan (official reference; override with --backend cuda|metal|cpu)"
    BACKEND="vulkan"
  fi
  log "Hardware detection (read-only)"
  python3 "$REPO_DIR/scripts/detect_hardware.py" 2>/dev/null | sed 's/^/    /'
  info "recommended backend: $BACKEND (auto-selected; override with --backend <name>)"
fi
case "$BACKEND" in vulkan|cuda|metal|cpu) ;; *) die "unknown backend: $BACKEND (use auto|vulkan|cuda|metal|cpu)";; esac
[[ "$OS" == "Darwin" && "$WITH_LANES" == "1" ]] && die "--lanes uses systemd --user units (Linux only)"
if [[ "$OS" == "Darwin" && "$DO_START" == "1" ]]; then warn "no systemd on macOS: --no-start implied (start manually, see README)"; DO_START=0; fi

log "Plan"
info "os=$OS distro=${DISTRO:-n/a} arch=$ARCH backend=$BACKEND jobs=$JOBS"
info "prefix=$PREFIX"
info "models_dir=$MODELS_DIR"
if [[ $DO_ENGINE == 0 ]]; then info "engine: skipped (--no-engine: control-plane only)"; elif [[ $DO_BUILD == 1 ]]; then info "engine: clone $FORK_URL @ $FORK_REF + MiniV patches + build"; else info "engine: reuse existing build"; fi
info "options: deps=$DO_DEPS start=$DO_START lanes=$WITH_LANES wiki-llm=$WITH_WIKI librarian=$WITH_LIBRARIAN dry_run=$DRY_RUN"
if [[ "$DRY_RUN" == "1" ]]; then exit 0; fi
if [[ "$DETECT_JSON" != "" && -t 0 ]]; then  # interactive only: let the user accept the recommendation or abort
  read -r -p "Build with backend '$BACKEND'? [Y/n] " ans || ans="y"
  case "$ans" in n*|N*) die "aborted — re-run with --backend vulkan|cuda|metal|cpu";; esac
fi

command -v git >/dev/null || die "git is required"
if [[ "$DO_BUILD" == "1" ]]; then command -v cmake >/dev/null || die "cmake is required (or use --no-build)"; fi
[[ -d "$REPO_DIR/engine/patches" ]] || die "cannot find engine/patches in $REPO_DIR"

SUDO=""
maybe_sudo() { if [[ $EUID -eq 0 ]]; then "$@"; elif command -v sudo >/dev/null; then sudo "$@"; else "$@"; fi; }

# ---------------------------------------------------------------- dependencies
PKGS=""; VK_PKGS=""; CUDA_PKGS=""
if [[ "$DO_DEPS" == "1" && "$DO_BUILD" == "1" ]]; then
  log "Build dependencies (backend: $BACKEND)"
  case "$DISTRO" in
    ubuntu|debian|linuxmint|pop) PKGS="build-essential cmake git"; VK_PKGS="libvulkan-dev vulkan-tools glslang-tools"; CUDA_PKGS="nvidia-cuda-toolkit";;
    fedora|rhel|rocky|almalinux|nobara) PKGS="gcc gcc-c++ cmake git"; VK_PKGS="vulkan-devel vulkan-tools glslang-devel"; CUDA_PKGS="cuda-devel";;
    arch|endeavouros|manjaro|cachyos) PKGS="base-devel cmake git"; VK_PKGS="vulkan-headers vulkan-tools shaderc"; CUDA_PKGS="cuda";;
    opensuse*|sles) PKGS="gcc gcc-c++ cmake git"; VK_PKGS="vulkan-devel vulkan-tools glslang-devel"; CUDA_PKGS="cuda";;
    *) ;;
  esac
  [[ "$BACKEND" == "vulkan" ]] && PKGS="$PKGS $VK_PKGS"
  if [[ "$BACKEND" == "cuda" ]] && ! command -v nvcc >/dev/null 2>&1 && [[ ! -x /usr/local/cuda/bin/nvcc ]]; then
    warn "CUDA backend needs the CUDA toolkit (nvcc) — not found; install it (e.g. ${CUDA_PKGS:-NVIDIA CUDA SDK}) and re-run, or use --backend vulkan|cpu"
  fi
  if [[ "$OS" == "Darwin" ]]; then
    if command -v brew >/dev/null; then
      if [[ "$BACKEND" == "vulkan" ]]; then brew install cmake git vulkan-sdk; else brew install cmake git; fi
    else warn "Homebrew not found: install cmake and git yourself"; fi
  elif [[ -n "$PKGS" ]]; then
    if [[ $EUID -ne 0 ]] && ! command -v sudo >/dev/null; then
      warn "no sudo; install manually: $PKGS"
    else
      info "packages: $PKGS"
      case "$DISTRO" in
        ubuntu|debian|linuxmint|pop) maybe_sudo apt-get update -qq; maybe_sudo apt-get install -y -qq $PKGS;;
        fedora|rhel|rocky|almalinux|nobara) maybe_sudo dnf install -y -q $PKGS;;
        arch|endeavouros|manjaro|cachyos) maybe_sudo pacman -S --needed --noconfirm $PKGS;;
        opensuse*|sles) maybe_sudo zypper --non-interactive install $PKGS;;
      esac
    fi
  else
    warn "unknown distro '${DISTRO}': install cmake, a C/C++ toolchain, git$( [[ "$BACKEND" == "vulkan" ]] && echo ', Vulkan headers + glslang/glslc, vulkan-tools' )"
  fi
fi

# ---------------------------------------------------------------- engine
ENGINE_SRC="$PREFIX/engine/src"
BUILD_DIR="build-vulkan"
[[ "$BACKEND" == "metal" ]] && BUILD_DIR="build-metal"
[[ "$BACKEND" == "cuda" ]] && BUILD_DIR="build-cuda"
[[ "$BACKEND" == "cpu" ]] && BUILD_DIR="build-cpu"
if [[ "$DO_BUILD" == "1" ]]; then
  log "Engine: TurboQuant fork + MiniV patch series"
  mkdir -p "$PREFIX/engine"
  if [[ ! -d "$ENGINE_SRC/.git" ]]; then git clone "$FORK_URL" "$ENGINE_SRC"; else info "reusing existing clone at $ENGINE_SRC"; fi
  ( cd "$ENGINE_SRC" && { git checkout -q --detach "$FORK_REF" 2>/dev/null || { git fetch -q origin && git checkout -q --detach "$FORK_REF"; }; } )
  if git -C "$ENGINE_SRC" log --oneline -8 | grep -q "MiniV" || [[ -f "$ENGINE_SRC/.miniv-series-applied" ]]; then
    info "MiniV patch series already applied"
  else
    info "applying $(ls "$REPO_DIR"/engine/patches/*.patch | wc -l) patches"
    git -C "$ENGINE_SRC" config user.name  >/dev/null 2>&1 || git -C "$ENGINE_SRC" config user.name  "MiniV Local Stack installer"
    git -C "$ENGINE_SRC" config user.email >/dev/null 2>&1 || git -C "$ENGINE_SRC" config user.email "installer@localhost"
    git -C "$ENGINE_SRC" am -q "$REPO_DIR"/engine/patches/*.patch
    touch "$ENGINE_SRC/.miniv-series-applied"
  fi
  log "Building ($BACKEND) into $ENGINE_SRC/$BUILD_DIR — log: $PREFIX/engine/build.log"
  CMAKE_ARGS="-DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF -DLLAMA_BUILD_UI=ON -DLLAMA_USE_PREBUILT_UI=ON -DGGML_NATIVE=ON"
  case "$BACKEND" in
    vulkan) CMAKE_ARGS="$CMAKE_ARGS -DGGML_VULKAN=ON -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_AVX512=OFF";;
    metal)  CMAKE_ARGS="$CMAKE_ARGS -DGGML_METAL=ON";;
    cuda)   CMAKE_ARGS="$CMAKE_ARGS -DGGML_CUDA=ON -DGGML_VULKAN=OFF";;
    cpu)    CMAKE_ARGS="$CMAKE_ARGS -DGGML_VULKAN=OFF";;
    *) die "unknown backend: $BACKEND";;
  esac
  # shellcheck disable=SC2086
  ( cd "$ENGINE_SRC" && cmake -S . -B "$BUILD_DIR" $CMAKE_ARGS $EXTRA_CMAKE && cmake --build "$BUILD_DIR" --config Release -j "$JOBS" ) >"$PREFIX/engine/build.log" 2>&1 \
    || { tail -n 40 "$PREFIX/engine/build.log"; die "engine build failed (full log: $PREFIX/engine/build.log)"; }
  [[ -x "$ENGINE_SRC/$BUILD_DIR/bin/llama-server" ]] || die "llama-server not produced"
  info "$("$ENGINE_SRC/$BUILD_DIR/bin/llama-server" --version 2>&1 | head -n 1)"
fi
if [[ "$DO_ENGINE" == "1" ]]; then
  [[ -x "$ENGINE_SRC/$BUILD_DIR/bin/llama-server" ]] || die "engine binary missing: $ENGINE_SRC/$BUILD_DIR/bin/llama-server (run without --no-build)"
else
  warn "--no-engine: control-plane install only (no engine check); the router/lane units will not start until an engine is built"
fi

# ---------------------------------------------------------------- files
log "Installing files into $PREFIX"
mkdir -p "$PREFIX"/{bin,router,lanes,ops,integrations,optional,docs,recipes,state}
render() {  # render <src> <dst>: replace path tokens with this host's values
  local src="$1" dst="$2"
  mkdir -p "$(dirname "$dst")"
  sed -e "s#__MINIV_STACK_HOME__#$PREFIX#g" -e "s#__MINIV_MODELS_DIR__#$MODELS_DIR#g" -e "s#__HOME__#$HOME#g" -e "s#__MINIV_BUILD_DIR__#$BUILD_DIR#g" "$src" > "$dst"
  if [[ -x "$src" ]]; then chmod 755 "$dst"; fi   # keep exec bit; never let a non-exec return 1 under set -e
}
render "$REPO_DIR/bin/llama-server-miniv" "$PREFIX/bin/llama-server-miniv"
for f in "$REPO_DIR"/ops/bin/*; do [[ -f "$f" ]] || continue; render "$f" "$PREFIX/bin/$(basename "$f")"; done
render "$REPO_DIR/router/bin/miniv-router-smoke" "$PREFIX/bin/miniv-router-smoke"
if [[ -f "$PREFIX/router/miniv-router-models.ini" ]]; then
  cp -p "$PREFIX/router/miniv-router-models.ini" "$PREFIX/router/miniv-router-models.ini.bak-$TS"; info "kept existing presets (backup .bak-$TS)"
else
  render "$REPO_DIR/router/miniv-router-models.ini.template" "$PREFIX/router/miniv-router-models.ini"
fi
for d in templates jev-schemas; do mkdir -p "$PREFIX/router/$d"; cp -R "$REPO_DIR/router/$d/." "$PREFIX/router/$d/"; done
for f in "$REPO_DIR"/lanes/bin/*; do [[ -f "$f" ]] || continue; render "$f" "$PREFIX/lanes/bin/$(basename "$f")"; done
mkdir -p "$PREFIX/lanes/config" "$PREFIX/lanes/logs" "$PREFIX/lanes/tests"
[[ -f "$PREFIX/lanes/config/miniv-lanes.json" ]] || render "$REPO_DIR/lanes/config/miniv-lanes.example.json" "$PREFIX/lanes/config/miniv-lanes.json"
for f in "$REPO_DIR"/lanes/tests/*; do [[ -f "$f" ]] || continue; render "$f" "$PREFIX/lanes/tests/$(basename "$f")"; done
for d in docs recipes integrations optional engine/patches; do
  mkdir -p "$PREFIX/$d"
  (cd "$REPO_DIR/$d" && find . -type f -print0) | while IFS= read -r -d '' f; do
    case "$f" in
      *.md|*.sh|*.service|*.timer|*.conf|*.json|*.py|*.ts|*.yml|*.txt) render "$REPO_DIR/$d/$f" "$PREFIX/$d/$f";;
      *) mkdir -p "$PREFIX/$d/$(dirname "$f")"; cp -p "$REPO_DIR/$d/$f" "$PREFIX/$d/$f";;
    esac
  done
done
cp -p "$REPO_DIR/README.md" "$REPO_DIR/LICENSE" "$PREFIX/" 2>/dev/null || true
cp -p "$REPO_DIR/README.md" "$PREFIX/docs/README.md" 2>/dev/null || true   # shown in the Command Center runbooks panel
# Command Center UI (served by the Health API at http://127.0.0.1:8788/) + build-info + admin token for optional control
mkdir -p "$PREFIX/ui"
cp -p "$REPO_DIR/ops/ui/miniv-stack-home.html" "$PREFIX/ui/miniv-stack-home.html"
if command -v python3 >/dev/null 2>&1; then
  ENGINE_VERSION=""; ENGINE_COMMIT=""
  [[ -x "$ENGINE_SRC/$BUILD_DIR/bin/llama-server" ]] && ENGINE_VERSION="$("$ENGINE_SRC/$BUILD_DIR/bin/llama-server" --version 2>&1 | head -n 1 | tr -d '"\\')"
  [[ -d "$ENGINE_SRC/.git" ]] && ENGINE_COMMIT="$(git -C "$ENGINE_SRC" rev-parse --short HEAD 2>/dev/null || true)"
  BI_OUT="$PREFIX/state/build-info.json" BI_BACKEND="$BACKEND" BI_DIR="$BUILD_DIR" BI_CMAKE="${CMAKE_ARGS:-}" BI_VER="$ENGINE_VERSION" BI_COMMIT="$ENGINE_COMMIT" BI_DETECT="$DETECT_JSON" \
    python3 -c 'import json,os,datetime; d={"backend":os.environ["BI_BACKEND"],"build_dir":os.environ["BI_DIR"],"cmake_args":os.environ["BI_CMAKE"],"engine_version":os.environ["BI_VER"],"engine_commit":os.environ["BI_COMMIT"],"installed_at":datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")};
try: d["detected"]={k:v for k,v in json.loads(os.environ["BI_DETECT"]).items() if k in ("os","arch","cpu","ram_gb","gpus")}
except Exception: pass
json.dump(d,open(os.environ["BI_OUT"],"w"),indent=2)' 2>/dev/null || true
  if [[ ! -f "$PREFIX/state/admin.token" ]]; then (umask 077; python3 -c 'import secrets;print(secrets.token_urlsafe(24))' > "$PREFIX/state/admin.token" 2>/dev/null || true); fi
fi
[[ -f "$PREFIX/state/build-info.json" ]] || printf '{"backend":"%s","build_dir":"%s","note":"written without detection"}\n' "$BACKEND" "$BUILD_DIR" > "$PREFIX/state/build-info.json"
mkdir -p "$HOME/.local/bin"
for f in miniv-router-smoke miniv-router-healthcheck miniv-router-usage-snapshot miniv-health-api.py miniv-lane-scorecard; do
  if [[ -f "$PREFIX/bin/$f" ]]; then ln -sf "$PREFIX/bin/$f" "$HOME/.local/bin/$f"; fi
done

# ---------------------------------------------------------------- systemd units (Linux)
UNITS="$HOME/.config/systemd/user"
render_to() { render "$1" "$2"; }
install_units() {  # install_units <dir>
  local src="$1"; [[ -d "$src" ]] || return 0
  local f n
  for f in "$src"/*.service "$src"/*.timer "$src"/*.path; do
    [[ -e "$f" ]] || continue
    n="$(basename "$f")"
    if [[ -f "$UNITS/$n" ]] && ! cmp -s <(sed -e "s#__MINIV_STACK_HOME__#$PREFIX#g" -e "s#__HOME__#$HOME#g" -e "s#__MINIV_BUILD_DIR__#$BUILD_DIR#g" "$f") "$UNITS/$n"; then cp -p "$UNITS/$n" "$UNITS/$n.bak-$TS"; fi
    render_to "$f" "$UNITS/$n"
  done
  for d in "$src"/*.d; do
    [[ -d "$d" ]] || continue
    mkdir -p "$UNITS/$(basename "$d")"
    for f in "$d"/*.conf; do if [[ -e "$f" ]]; then render_to "$f" "$UNITS/$(basename "$d")/$(basename "$f")"; fi; done
  done
}
if [[ "$OS" == "Linux" ]]; then
  log "systemd --user units ($UNITS)"
  mkdir -p "$UNITS"
  install_units "$REPO_DIR/ops/systemd"
  if [[ "$WITH_LANES" == "1" ]]; then install_units "$REPO_DIR/lanes/systemd"; else rm -f "$UNITS/miniv-flash-lane-preflight.service" "$UNITS/miniv-flash-container-gate.service"; fi
  if [[ "$WITH_WIKI" == "1" ]]; then install_units "$REPO_DIR/optional/wiki-llm"; fi
  if [[ "$WITH_LIBRARIAN" == "1" ]]; then install_units "$REPO_DIR/optional/local-librarian-mcp"; fi
  systemctl --user daemon-reload 2>/dev/null || warn "systemctl --user daemon-reload failed (no user session bus?): run 'systemctl --user daemon-reload' before starting units"
fi

# ---------------------------------------------------------------- optional components
if [[ "$WITH_WIKI" == "1" ]]; then
  log "Wiki-LLM (MkDocs) — http://127.0.0.1:9120"
  command -v python3 >/dev/null || die "python3 required for --wiki-llm"
  W="$PREFIX/optional/wiki-llm"; mkdir -p "$W/wiki"
  if [[ ! -d "$W/wiki/.venv" ]]; then python3 -m venv "$W/wiki/.venv"; fi   # the unit expects wiki/.venv/bin/mkdocs
  "$W/wiki/.venv/bin/pip" install -q -r "$W/requirements.txt"
  if [[ ! -f "$W/wiki/mkdocs.yml" ]]; then mkdir -p "$W/wiki/docs"; cp -p "$REPO_DIR/optional/wiki-llm/skeleton/mkdocs.yml" "$W/wiki/mkdocs.yml"; cp -p "$REPO_DIR/optional/wiki-llm/skeleton/index.md" "$W/wiki/docs/index.md"; fi
  if [[ "$OS" == "Linux" ]]; then systemctl --user enable --now wiki-llm.service; fi
  info "put your Markdown under $W/wiki/docs/ (see $W/README.md)"
fi
if [[ "$WITH_LIBRARIAN" == "1" ]]; then
  log "Local Librarian MCP launcher"
  render "$REPO_DIR/optional/local-librarian-mcp/local-librarian-mcp" "$PREFIX/bin/local-librarian-mcp"
  if [[ ! -d "${HERMES_HOME:-$HOME/.hermes}/plugins/local_librarian" ]]; then
    warn "local_librarian plugin not found under \${HERMES_HOME:-$HOME/.hermes}/plugins — launcher installed but inactive (see optional/local-librarian-mcp/README.md)"
  elif [[ "$OS" == "Linux" ]]; then systemctl --user enable --now local-librarian-mcp.service; fi
fi

# ---------------------------------------------------------------- start + verify
if [[ "$DO_START" == "1" && "$OS" == "Linux" ]]; then
  log "Starting MiniV router"
  [[ -d "$MODELS_DIR" ]] || warn "models dir does not exist yet: $MODELS_DIR — the router will start but presets pointing at missing files will not load"
  systemctl --user enable --now miniv-router.service miniv-router-healthcheck.timer miniv-router-watchdog.timer miniv-router-usage-snapshot.timer miniv-health-api.service
  if [[ "$WITH_LANES" == "1" ]]; then systemctl --user enable --now miniv-lane-scorecard.timer; fi
  info "waiting for /health (first model load can take ~60-90 s)..."
  ok=0
  for _ in $(seq 1 90); do
    if curl -fsS "$ROUTER_URL/health" >/dev/null 2>&1; then ok=1; break; fi
    sleep 2
  done
  if [[ "$ok" != "1" ]]; then systemctl --user --no-pager status miniv-router.service | tail -n 15 || true; journalctl --user -u miniv-router.service -n 30 --no-pager || true; die "router did not become healthy"; fi
  log "Smoke"
  "$PREFIX/bin/miniv-router-smoke" || warn "smoke reported issues (see above)"
  if [[ "$WITH_WIKI" == "1" ]]; then curl -fsS "http://127.0.0.1:9120/" >/dev/null && info "wiki-llm: ok" || warn "wiki-llm not answering on :9120"; fi
fi

log "Done"
cat <<EOF

  Router API     $ROUTER_URL  (OpenAI-compatible: /v1/chat/completions, /v1/models)
  Router web UI  $ROUTER_URL
  Presets        $PREFIX/router/miniv-router-models.ini   <- point [model] paths at your GGUF files, then: systemctl --user restart miniv-router
  Lanes config   $PREFIX/lanes/config/miniv-lanes.json    $(if [[ $WITH_LANES == 1 ]]; then echo "(start one: systemctl --user start miniv-lane@<name>)"; else echo "(installed without --lanes)"; fi)
  Command Center http://127.0.0.1:8788/   (Stack Home SPA: live metrics, services, guards, journal, runbooks — read-only by default)
  Control         opt-in: bash $REPO_DIR/scripts/enable-control.sh   (token-guarded restart/smoke from the SPA)
  Health API      http://127.0.0.1:8788/health   ($PREFIX/bin/miniv-health-api.py)
  Build           backend=$BACKEND -> $BUILD_DIR   $( [[ "$DO_ENGINE" == "1" ]] || printf '[engine not installed: --no-engine] ' )(details: $PREFIX/state/build-info.json)
  Docs           $PREFIX/docs/  · recipes: $PREFIX/recipes/
  Logs           journalctl --user -u miniv-router.service -f
  Uninstall      bash $REPO_DIR/scripts/uninstall.sh
EOF
