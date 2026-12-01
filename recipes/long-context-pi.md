# `long-context-pi` — probe de contexto largo con un agente (Pi) sobre la lane

Objetivo: demostrar que una sesión de agente de 30K+ tokens mantiene el needle, no trunca y **reutiliza el prompt
cache** entre turnos (sin re-prefill).

## Probe
* Harness: `probe_long_ctx.sh` (r6, tag `longctx-20261130T031459`), cliente Pi, lane de chat.
* Se inyecta un archivo con un needle único (`ZEBRA-COBALTO-91 — caduca el 30 de junio de 2031 (verificado en la línea
  520 del archivo)`) y se pide al agente que lo recupere.

## Resultado (recibo `miniv-inkling-longctx/v2`)

| Campo | Valor |
|---|---|
| Tokens (prefill) | **30.285 → 34.605** |
| Tokens generados | +1.103 |
| `truncated` | **0** |
| Needle | recuperado literal |
| Sesión JSONL | `cacheRead 35.708`, `input 44`, `output 124` → el contexto largo se leyó **desde caché** |
| Duración | `pi probe rc=0 seconds=459` |

## Por qué importa
El mismo patrón es el que fallaba en producción cuando el prompt cache se desalojaba (F1): sin caché, un contexto de
30–100K implica re-prefill de minutos por turno. Este probe es la prueba de que, con la caché intacta, el turno largo
es barato (`input 44`).

## Pitfall del recibo
Con `set -euo pipefail`, un `ls -t … | head -1` produjo SIGPIPE después de `pi probe rc=0` y el recibo quedó vacío:
el probe fue correcto, el recibo no. Fix: `ls … | head -1 || true` y un finalizador (`finalize_longctx_receipt.py`)
que escribe el recibo v2 post-hoc desde los artefactos primarios. Regla: **el recibo se escribe desde artefactos, y el
éxito del probe no se deduce del `rc` del wrapper**.
