# Health checks mecánicos: nunca con un turno de LLM

## Qué pasó
Un job de mantenimiento ("mantener vivo el endpoint CDP de Chromium", cada 5 min) estaba configurado como una
tarea *agéntica*: el scheduler abría un turno de LLM, el modelo leía el prompt (~1.028 tokens), intentaba
`execute_code` (bloqueado), caía a `terminal` y ejecutaba `bash chromium-cdp-health.sh`; luego el propio turno
generaba 1–2 requests más (1.369 / 1.496 / 2.559 tokens). Durante **20.761 ejecuciones** eso fue un latido constante
de ~1.028 tokens cada 5–7 min contra el router: requests que, en un host con `--models-max 1`, **desalojaban el
prompt cache** de la sesión larga en curso (causa F1 de `docs/lessons-2026-11-30.md`).

## Regla
> Si el check se puede expresar como un script (HTTP 200, puerto abierto, proceso vivo, archivo presente), el job
> se ejecuta **sin modelo**: `no_agent: true` + `script`. Stdout vacío = sano y silencioso; exit ≠ 0 = alerta.

## Cómo se hace (Hermes Agent cron)

```bash
hermes -p <profile> cron edit <job-id> --no-agent --script chromium-cdp-health.sh --prompt ""
# semántica: no_agent: true + script relativo a <profile>/scripts/ ; backup previo de cron/jobs.json
hermes -p <profile> cron runs <job-id>     # debe mostrar "Mode: no_agent (script)", "Status: silent"
```

Plantilla de script (`ops/examples/chromium-cdp-health.sh`):

```bash
#!/usr/bin/env bash
# MECHANICAL health check: keeps a Chromium CDP endpoint alive. Empty stdout = healthy. Non-zero = alert.
set -euo pipefail
PORT=9222
probe() { curl -fsS --max-time 5 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; }
if probe; then exit 0; fi
"${CDP_HEALTH_SCRIPT:-$HOME/bin/chromium-cdp-health.sh}" >/dev/null 2>&1 || true
for _ in 1 2 3 4 5 6; do probe && exit 0; sleep 5; done
echo "chromium-cdp-health: CDP :$PORT not answering after recovery attempt" >&2
exit 1
```

Con `systemd` es lo mismo: `miniv-router-healthcheck.service` (`ExecStart=~/.local/bin/miniv-router-healthcheck`,
timer cada 5 min) no gasta tokens; el watchdog (cada 2 min) solo corre un smoke **real** dentro de `recover()`.

## Cómo detectar un latido escondido
1. `journalctl --user -u miniv-router.service | grep -E "prompt eval|n_past|tokens"` y mirar la cadencia de prompts del
   mismo tamaño (`:X0:38`, `:X5:38`).
2. `ss -tnp | grep 9161` en el instante de la request → qué proceso es el cliente.
3. Revisar los crons del agente: `jobs.json` del perfil; clasificar cada job en *mecánico* (→ `no_agent`) o
   *deliberadamente LLM* (curaduría de wiki, resúmenes).
4. Verificar después: cero requests de ese tamaño en la ventana siguiente y el endpoint sigue vivo.
