# Recetas medidas

Cada receta = un preset completo (los mismos flags que `router/miniv-router-models.ini.template` o
`lanes/config/miniv-lanes.example.json`) **+ los números obtenidos con él** en el host de referencia. Todas las cifras
salen de recibos guardados (sesiones JSONL, `llama-bench`, probes con stdout). No hay estimaciones.

**Host de referencia:** AMD Ryzen AI Max 385 (Strix Halo), Radeon 8050S iGPU (RADV, Vulkan 1.4), 64 GB UMA de los
cuales ~16 GB son RAM de sistema y el resto GTT/VRAM. Motor: TurboQuant fork + serie MiniV, Vulkan, AVX off.
En otra máquina los números cambian; **las proporciones y las causas no**.

| Receta | Uso | Decode | Prefill | Contexto | Real-work |
|---|---|---|---|---|---|
| [`default-35b-moe-q6`](default-35b-moe-q6.md) | router por defecto, agentes de código | **48.0 tok/s** | 294 tok/s (suelo 1.50 s + 3.7 ms/tok) | 131072 | 203 s / 11 turnos |
| [`chat-q4-lane`](chat-q4-lane.md) | lane bajo demanda, chat/compactación | **23.6 tok/s** | 140 tok/s | 131072 | 1.621 s / 22 turnos |
| [`ubatch-ab`](ubatch-ab.md) | A/B `-ub 512` vs `1024` (lane de chat) | — | **309.4 vs 291.7** (pp4096) | 32768 | — |
| [`long-context-pi`](long-context-pi.md) | probe de contexto largo con agente | — | — | 34.6K alcanzados | 459 s |
| [`low-vram-weights-lanes`](low-vram-weights-lanes.md) | pesos alternativos: Fast / max-context / combinado (2 pesos, 6 lanes) | **57.8 / 48.8 tok/s** (batería, sin draft) | 150 / 136 tok/s | 262144 (aguja 3/3 a 145.9K) | carga real 171–198 s |

## Cómo validar una receta en tu máquina (orden mínimo)

1. `llama-bench -m <gguf> -p 512,2048,4096 -n 128` con los flags de la receta → pp/tg.
2. Perplexity + needle (gates por modelo) con el KV cache de la receta (`turbo4/turbo3`).
3. Un caso real-work con KPIs objetivos (p. ej. `check_kpis.py` del harness) y recibo.
4. Cold start (load) y memoria residente; anótalos: condicionan `MemoryMax` y `--cache-ram`.
5. Solo entonces mover `load-on-startup = true` al alias.

Regla aprendida: cada fase escribe su propio `cmp_summary-<tag>.json`; el `rc` de la unidad no es evidencia.
