# `chat-q4-lane` — lane bajo demanda (dense pequeño, Q4_K_XL, 128K)

Clase de modelo: **dense pequeño** (≤10B) en **Q4_K_XL** (formato Unsloth Dynamic), para chat, compactación y
tareas donde el MoE por defecto es exceso. Corre como **lane** (custodia exclusiva de GPU: el router se detiene
mientras la lane reside y se restaura al parar).

## Preset (de `lanes/config/miniv-lanes.example.json`)

```json
{
  "name": "example-chat-q4",
  "role": "Standalone chat lane: small dense Q4_K_XL, FA on, ctx 131072, no draft",
  "model_path": "__MINIV_MODELS_DIR__/chat/your-model-Q4_K_XL.gguf",
  "port": 9240, "host": "127.0.0.1",
  "flags": ["-ngl", "99", "-c", "131072", "-b", "2048", "-ub", "512", "--no-mmap", "-t", "7",
            "--cache-type-k", "turbo4", "--cache-type-v", "turbo3", "--jinja", "--cache-reuse", "256",
            "--temp", "0.7", "--top-p", "0.95", "--top-k", "20", "--min-p", "0.0", "--flash-attn", "1"]
}
```
Envelope del drop-in: `MemoryMax=13G`, `TasksMax=512`, `RuntimeMaxUSec=4h` (antes `100 min`: cortó sesiones activas).

## Medido (host de referencia)

| Métrica | Valor | Fuente |
|---|---|---|
| Decode | **23.6 tok/s** | sesión real-work |
| Prefill | **140 tok/s** | sesión real-work |
| Cold start de la lane | **71.4 s** (preflight + carga) | journal de la lane |
| Real-work (mismo dataset) | **1.621 s**, 22 turnos, out 24.371 tokens, ctx 36.6K, `static_pass` | recibo `realwork` |
| Compactación | 12.383 tokens a ~23 tok/s ≈ **15 min** (4 compactaciones en 58 turnos) | sesión de agente |
| `-ub 512` vs `1024` | prefill pp4096 309.44 ±0.95 vs 291.74 ±0.75 tok/s → **512** | `llama-bench`, ver `ubatch-ab.md` |

## Notas
* Misma corrección que el default en el real-work (ambos `static_pass`), ~8× más lenta: úsala donde la latencia no
  importe y la memoria sí (deja ~13 GB de envelope para no pelear con el router al restaurarse).
* El cliente debe tolerar el cold start (70 s) y el `contextWindow` debe coincidir con la lane (131072): con 65536
  compactaba antes y más veces, a 23 tok/s eso son minutos.
* `retry.maxRetries=2` en el cliente: un `UND_ERR_SOCKET` transitorio no debe matar la sesión.
