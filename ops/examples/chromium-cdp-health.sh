# Example of a MECHANICAL health check (no LLM turn): keeps a Chromium CDP endpoint alive.
# Used by schedulers as a no-agent script: empty stdout = healthy/silent, non-zero exit = alert.
# Point AGENCY_SCRIPT at your own CDP keepalive script.
# ============================================================================
# Replaces the LLM-driven cron job "Chromium CDP Health Check" (1cf0857ed013),
# created 2026-04-23, which spent one ~1K-token inference turn plus tool calls
# (execute_code -> BLOCKED -> terminal) every 5 minutes just to run the agency
# script below: ~288 LLM turns/day on the router's single slot, and (before the
# 2026-12-01 cache-ram fix) each run evicted the prompt cache of long sessions.
#
# Contract (hermes cron, no_agent mode):
#   - empty stdout  -> silent run (nothing delivered)
#   - non-zero exit -> failure alert delivered by the scheduler
#
# The agency script keeps its own log in /tmp/chromium_cdp.log and prints
# nothing to stdout, so healthy runs stay silent.
# ============================================================================
set -u

# Hermes profile overrides HOME for background processes; the agency script
# and browser-harness need the real home.
export HOME=__HOME__

AGENCY_SCRIPT="${CDP_HEALTH_SCRIPT:-$HOME/bin/chromium-cdp-health.sh}"
LOGFILE="/tmp/chromium_cdp.log"
CDP_URL="http://127.0.0.1:9222/json/version"

if [ ! -f "$AGENCY_SCRIPT" ]; then
    echo "chromium-cdp-health: agency script missing: $AGENCY_SCRIPT"
    exit 1
fi

bash "$AGENCY_SCRIPT"

if curl -s -o /dev/null --max-time 3 "$CDP_URL"; then
    exit 0
fi

echo "chromium-cdp-health: CDP :9222 not responding after health script"
echo "--- last log lines ($LOGFILE) ---"
tail -n 15 "$LOGFILE" 2>/dev/null
exit 1
