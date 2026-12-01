# Troubleshooting

Cada fila: síntoma real observado → causa raíz demostrada → fix. Nada de "intenta reiniciar".

## Motor / router

| Síntoma | Causa raíz | Fix |
|---|---|---|
| `EngineDied: the engine exited before it was ready` al arrancar | Con `--models-max 1`, una 2.ª request durante la carga desalojaba el modelo **que aún cargaba** | parche 3 (`0003-server-never-LRU-evict…`); no desactivar |
| `ErrorDeviceLost` en prompts ≥111K tokens | Dos residentes (router + lane/otro modelo) en memoria unificada | una sola residente: `--models-max 1`, lanes con custodia exclusiva |
| `expert_layout.cpp:418` rechaza un pack | pack `native_experts.txt v6` con motor que soporta hasta v5 | usar pack v5 o motor actualizado; el caso quedó cerrado como *blocked* con recibo, no forzado |
| Cliente recibe 500 al cambiar de modelo con otro cargado | `models_max` bloqueaba el switch sin señal de reintento | parche 4: **503 + Retry-After**; el cliente reintenta |
| Turnos de 18–20 min con `cacheRead=0` tras un prompt de 105K | evicción del prompt cache: entrada de ~519 MiB, `cache-ram 2048` y requests externas de 1–15K ("making room for prompt cache entry, removing oldest entry") | `--cache-ram 4096` (drop-in `zz-cache-ram.conf`); ver `cacheRead` en el JSONL de sesión |
| `Service reached runtime time limit` en la lane con sesión activa | `RuntimeMaxSec=100 min` | drop-in `RuntimeMaxUSec=4h` + `MemoryMax/TasksMax` |
| `http client error: Connection handling canceled` tras turnos grandes | cancelación al cambiar/descargar modelo con el stream activo | parche 5 (protección de streams activos frente a LRU) |
| `/health` ok pero `/v1/models` sin `loaded` | la salud responde antes de que el modelo cargue | esperar `status.value == loaded` (60–90 s en cold start) antes de medir |
| `-ub` y `cache-ram` cambiados en el INI no hacen nada | esos flags son de línea de comandos del server, no del preset | editar el drop-in `zz-*.conf` (repetir todos los flags) |
| Watchdog en `maintenance` tras reboot | lock `~/.cache/miniv-router-maintenance.lock` huérfano (custodia interrumpida) | `miniv-flash-custody recover-orphan` (recibo con `boot_id`) |

## Benchmarks y evidencia

| Síntoma | Causa raíz | Fix |
|---|---|---|
| Unidad terminó `rc=0` pero la ventana marca `rc=1` | `cmp_window.sh` deriva el resultado **solo** de `cmp_summary-<tag>.json`; fases custom no lo escribían | cada fase escribe su propio `cmp_summary`; `finished=ok` solo si ambas ramas tienen filas |
| Recibo vacío tras un probe correcto | `set -euo pipefail` + `ls … | head -1` → SIGPIPE | `ls … | head -1 || true` |
| Épocas de journal vacías | `--since`/`--until` con epoch sin `@` | `--since @T0 --until @T1` con `date -u -d` |
| Conteo de "guardrails disparados" inflado | contar banners/compactaciones en vez de `toolResult isError=true` | contar solo `toolResult isError` (10 líneas crudas → 4 bloqueos reales en 1 turno) |
| `cacheRead=0` tratado como veredicto | es una señal de investigación, no causalidad | correlacionar con logs de evicción del router |

## Cliente agéntico (Pi)

| Síntoma | Causa raíz | Fix |
|---|---|---|
| `terminated: other side closed (UND_ERR_SOCKET)` mata la sesión | `retry.maxRetries=0` | `retry.maxRetries=2` |
| Compactación de 12.383 tokens tarda 15 min | `contextWindow=65536` (compacta antes y más veces) a ~23 tok/s | `contextWindow=131072` (coincide con la lane) |
| `LOOP_GUARD_TRIPPED` en iteraciones legítimas (re-ejecutar un probe, grep de versión) | límite de 2 acciones idénticas / 25 tool calls / 8 bash por turno | `maxIdenticalSession=5`, `maxToolCallsPerTurn=60`, `maxBashCallsPerTurn=24`, advisory a 45 |
| Un `bash` añade 33K tokens al contexto | salida de comando enorme sin poda | request governor (poda) + `HANDOFF_REQUIRED` como aviso, no corte |

## Build

| Síntoma | Fix |
|---|---|
| `glslangValidator`/`glslc` not found | instalar `glslang-tools` (Debian/Ubuntu), `glslang-devel` (Fedora), `shaderc` (Arch) o el Vulkan SDK |
| `git am` falla por identidad | el installer configura `user.name/email` local del clone |
| `llama-server --version` no imprime | `LD_LIBRARY_PATH` debe apuntar a `engine/src/build-vulkan/bin` (el launcher lo hace) |
| Vulkan no detecta el device | driver Vulkan ≥1.3 (`vulkaninfo --summary`); en AMD, RADV reciente (el host de referencia usa un build aislado de Mesa RADV — opcional, ver `ops/systemd/optional/`) |
