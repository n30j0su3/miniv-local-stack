#!/usr/bin/env bash
# MiniV Local Stack uninstaller (Linux). Stops units, removes unit files and symlinks, restores any unit
# backup the installer made (.bak-<ts>), keeps $PREFIX unless --purge is given.
# Refuses to run when the stack is not installed at $PREFIX (protects host services with similar names).
set -euo pipefail
PREFIX="${MINIV_STACK_HOME:-$HOME/.local/share/miniv-stack}"
PURGE=0; FORCE=0
for a in "$@"; do
  case "$a" in
    --purge) PURGE=1;;
    --force) FORCE=1;;
    -h|--help) sed -n '2,4p' "$0" | sed 's/^# \{0,1\}//'; echo "usage: uninstall.sh [--purge] [--force]   (MINIV_STACK_HOME overrides $PREFIX)"; exit 0;;
    *) echo "uninstall.sh: unknown option '$a' (try --help)" >&2; exit 2;;
  esac
done
UNITS="$HOME/.config/systemd/user"

if [[ "$FORCE" != "1" && ! -x "$PREFIX/bin/llama-server-miniv" ]]; then
  echo "refusing: MiniV Local Stack is not installed at $PREFIX (no bin/llama-server-miniv)." >&2
  echo "Nothing was touched. Set MINIV_STACK_HOME or pass --force to remove units/symlinks anyway." >&2
  exit 3
fi

# A unit is ours when the installed file points into $PREFIX or the installer left a .bak-<ts> of a previous one.
ours() { grep -qF "$PREFIX" "$UNITS/$1" 2>/dev/null || compgen -G "$UNITS/$1.bak-*" >/dev/null; }
newest_backup() { ls -1t "$UNITS/$1".bak-* 2>/dev/null | head -n 1 || true; }

for u in miniv-router.service miniv-router-healthcheck.timer miniv-router-healthcheck.service \
         miniv-router-watchdog.timer miniv-router-watchdog.service miniv-router-usage-snapshot.timer \
         miniv-router-usage-snapshot.service miniv-lane-scorecard.timer miniv-lane-scorecard.service \
         miniv-health-api.service miniv-flash-lane-preflight.service miniv-flash-container-gate.service \
         miniv-flash-next@.service miniv-lane@.service \
         wiki-llm.service local-librarian-mcp.service; do
  case "$u" in
    wiki-llm.service|local-librarian-mcp.service)
      ours "$u" || continue;;   # optional components: never touch a unit this installer did not render
  esac
  systemctl --user disable --now "$u" >/dev/null 2>&1 || true
  bak="$(newest_backup "$u")"
  rm -f "$UNITS/$u"
  if [[ -n "$bak" ]]; then mv -f "$bak" "$UNITS/$u"; echo "restored previous $u ($(basename "$bak"))"; fi
  rm -f "$UNITS/$u".bak-* 2>/dev/null || true
done
# running lanes (template instances)
# running lanes (template instances) — a missing user bus must never abort the removal half-way
{ systemctl --user list-units 'miniv-*lane@*' --no-legend 2>/dev/null || true; } | awk '{print $1}' | while read -r u; do systemctl --user stop "$u" || true; done
rm -rf "$UNITS/miniv-router.service.d" "$UNITS/miniv-health-api.service.d" "$UNITS/miniv-flash-next@.service.d" "$UNITS/miniv-flash-next@"*.service.d 2>/dev/null || true
systemctl --user daemon-reload 2>/dev/null || true
for f in miniv-router-smoke miniv-router-healthcheck miniv-router-usage-snapshot miniv-health-api.py miniv-lane-scorecard local-librarian-mcp; do
  if [[ -L "$HOME/.local/bin/$f" ]]; then
    tgt="$(readlink -f "$HOME/.local/bin/$f" || true)"
    [[ "$tgt" == "$PREFIX"/* ]] && rm -f "$HOME/.local/bin/$f"
  fi
done
if [[ "$PURGE" == "1" ]]; then rm -rf "$PREFIX"; echo "removed $PREFIX"; else echo "kept $PREFIX (use --purge to remove the engine build, docs and state)"; fi
echo "MiniV Local Stack uninstalled."
