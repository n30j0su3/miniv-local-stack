#!/usr/bin/env bash
# MiniV Local Stack uninstaller (Linux). Stops units, removes unit files and symlinks.
# Keeps $PREFIX (models, logs, patches) unless --purge is given.
set -euo pipefail
PREFIX="${MINIV_STACK_HOME:-$HOME/.local/share/miniv-stack}"
PURGE=0; [[ "${1:-}" == "--purge" ]] && PURGE=1
UNITS="$HOME/.config/systemd/user"

for u in miniv-router.service miniv-router-healthcheck.timer miniv-router-healthcheck.service \
         miniv-router-watchdog.timer miniv-router-watchdog.service miniv-router-usage-snapshot.timer \
         miniv-router-usage-snapshot.service miniv-lane-scorecard.timer miniv-lane-scorecard.service \
         miniv-health-api.service miniv-flash-lane-preflight.service miniv-flash-container-gate.service \
         miniv-flash-next@.service miniv-lane@.service \
         wiki-llm.service local-librarian-mcp.service; do
  systemctl --user disable --now "$u" >/dev/null 2>&1 || true
  rm -f "$UNITS/$u" "$UNITS/$u.bak-"* 2>/dev/null || true
done
# running lanes (template instances)
systemctl --user list-units 'miniv-*lane@*' --no-legend 2>/dev/null | awk '{print $1}' | while read -r u; do systemctl --user stop "$u" || true; done
rm -rf "$UNITS/miniv-router.service.d" "$UNITS/miniv-flash-next@.service.d" "$UNITS/miniv-flash-next@"*.service.d 2>/dev/null || true
systemctl --user daemon-reload 2>/dev/null || true
for f in miniv-router-smoke miniv-router-healthcheck miniv-router-usage-snapshot miniv-health-api.py miniv-lane-scorecard local-librarian-mcp; do
  [[ -L "$HOME/.local/bin/$f" ]] && rm -f "$HOME/.local/bin/$f"
done
if [[ "$PURGE" == "1" ]]; then rm -rf "$PREFIX"; echo "removed $PREFIX"; else echo "kept $PREFIX (use --purge to remove models dir references, logs and the engine build)"; fi
echo "MiniV Local Stack uninstalled."
