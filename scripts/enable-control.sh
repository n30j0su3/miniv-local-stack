#!/usr/bin/env bash
# enable-control.sh — opt in to the token-guarded control actions of the MiniV Health API (restart/smoke from the Stack Home SPA).
# Writes ONE systemd --user drop-in (miniv-health-api.service.d/control.conf), reloads the daemon and restarts only that unit.
# Nothing else on the host is touched. Read-only mode stays the default until you run this.
#   bash scripts/enable-control.sh [--prefix DIR] [--disable]
set -euo pipefail

PREFIX="$HOME/.local/share/miniv-stack"
DISABLE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2;;
    --disable) DISABLE=1; shift;;
    -h|--help) sed -n '2,6p' "$0"; exit 0;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2;;
  esac
done
[[ "$PREFIX" == /* ]] || { echo "--prefix must be absolute" >&2; exit 2; }
[[ -f "$PREFIX/bin/miniv-health-api.py" ]] || { echo "MiniV stack not installed under $PREFIX (missing bin/miniv-health-api.py)" >&2; exit 3; }
systemctl --user show-environment >/dev/null 2>&1 || { echo "cannot reach the systemd --user manager (no user session bus?): nothing was changed" >&2; exit 4; }
UNIT="miniv-health-api.service"
DROP_DIR="$HOME/.config/systemd/user/$UNIT.d"
DROP="$DROP_DIR/control.conf"

if [[ "$DISABLE" == "1" ]]; then
  rm -f "$DROP"
  rmdir "$DROP_DIR" 2>/dev/null || true
  systemctl --user daemon-reload
  systemctl --user restart "$UNIT" 2>/dev/null || true
  echo "control disabled (drop-in removed): $DROP"
  exit 0
fi

mkdir -p "$DROP_DIR"
cat > "$DROP" <<'EOF'
[Service]
# Opt-in: allows POST /api/control and /api/smoke when the request carries X-Miniv-Token = <prefix>/state/admin.token
Environment=MINIV_STACK_ALLOW_CONTROL=1
EOF
systemctl --user daemon-reload
systemctl --user restart "$UNIT"
echo "control enabled for $UNIT"
echo "  token file : $PREFIX/state/admin.token   (paste it into the SPA 'Acciones locales' box; stored only in your browser's localStorage)"
echo "  disable    : bash $(dirname "$0")/enable-control.sh --disable"
echo "  SPA        : http://127.0.0.1:8788/"
