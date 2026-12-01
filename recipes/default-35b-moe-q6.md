# `default-35b-moe-q6` — router por defecto (MoE 35B-A3B, Q6_K + MTP, 128K)

Clase de modelo: **35B-A3B MoE**, cuantización **Q6_K**, con tensores **MTP** (draft), `mmproj` F32 opcional para
visión. Es el alias con `load-on-startup = true` (el único residente al arrancar).

## Preset (del INI de producción)

```ini
[default-35b-moe-q6]
mmap = false
model = __MINIV_MODELS_DIR__/35b-moe/<tu-modelo>-Q6_K.gguf
mmproj = __MINIV_MODELS_DIR__/35b-moe/<tu-mmproj>-F32.gguf
n-gpu-layers = 99
ctx-size = 131072
batch-size = 2048
ubatch-size = 1024
threads = 7
cache-type-k = turbo4
cache-type-v = turbo3
cache-reuse = 256
no-mmap = true
flash-attn = on
jinja = true
reasoning = on
reasoning-budget = 4096
reasoning-budget-message = Now stop thinking and produce the final deliverable. Be concrete and complete.
temperature = 0.7
top-p = 0.95
top-k = 20
min-p = 0.0
presence-penalty = 0.0
repeat-penalty = 1.0
spec-type = draft-mtp
spec-draft-n-max = 2
spec-draft-n-min = 1
load-on-startup = true
stop-timeout = 45
chat-template-file = __MINIV_STACK_HOME__/router/templates/qwen-fixed-v22/chat_template.jinja
```
Flags de línea de comandos (drop-in `zz-cache-ram.conf`): `--models-max 1 --parallel 1 --decision-seqs 12 --cache-ram 4096 --props --metrics --slots`.

## Medido (host de referencia)

| Métrica | Valor | Fuente |
|---|---|---|
| Decode | **48.0 tok/s** | sesión real-work (tokens out / tiempo de generación) |
| Prefill | **294 tok/s**; suelo por turno ≈ **1.50 s + 3.7 ms/tok** | sesiones de agente (75 min / 16 turnos) |
| Cold start (router) | modelo `loaded` a los ~64–67 s tras `restart` | journal del router |
| Real-work (64 pedidos / 15 SKUs, seed fija) | **203 s**, 11 turnos, tokens in 13.947 / out 7.249, `cacheRead 178.534`, ctx 21K, `static_pass` | recibo `realwork` |
| Prompt cache | 105K tokens ≈ **519 MiB** por entrada; con `cache-ram 2048` se desalojaba → turnos de 18–21 min; con `4096` no | journal ("removing oldest entry") |
| Request class validada | 120K (máx. observado 117.814 tokens) | perfil de producción |

## Notas
* `reasoning-budget 4096`: al agotarse se inyecta el mensaje "produce el entregable" (no silencio). Mantener el
  razonamiento alto mejora la calidad de salida; no suprimirlo.
* `threads = 7` deja núcleos para el sistema y para el cliente; con 16 hilos lógicos en el host de referencia fue lo
  que mejor midió. `batch 2048 / ubatch 1024` es la receta de producción de este modelo (el A/B `-ub` se hizo en la
  lane de chat, no aquí).
* Memoria: ~28 GB para el modelo (Q6_K + mmproj) + KV 128K con TurboQuant; con `--models-max 1` deja ~7–8 GB libres.
