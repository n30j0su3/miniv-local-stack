# Integración con Pi (agente de código)

## Tareas de artefactos grandes (HTML/JS ≥ 8 KB): presupuesto, partes y QA real
- Dimensiona `maxTokens` por lane: un archivo de 30–40 KB son ~10 k tokens de salida *antes* de razonar. 8 192 se agota
  (finish `length`, cero tool calls, o un `write` descartado que deriva en bucle). 16 384 para lanes de 64K+, 12 288 para 32–40K.
- Reglas en `AGENTS.md`: `write` con esqueleto funcional ≤ 5 k tokens + `edit`s por secciones; si un tool call se descarta
  por `length`, dividir (no repetir); tras un turno `length` sin tool calls, dejar de razonar y ejecutar.
- Antes de cerrar: `bash scripts/artifact-qa.sh <file>` hasta `PASS` (0 errores de consola, GLSL incluido, y canvas con
  contenido). `node --check` solo prueba sintaxis. Detalle y evidencia en [`docs/lessons-2026-12-02.md`](../../docs/lessons-2026-12-02.md).

Extensiones de [Pi](https://github.com/earendil-works/pi-mono) que hacen que un agente trabaje **con** el router en
lugar de contra él. Son ejemplos funcionales: adapta ids de lane/puertos a tu `lanes/config/miniv-lanes.json`.

| Archivo | Qué hace | Límites que funcionaron |
|---|---|---|
| `extensions/miniv-selector.ts` | elige provider/puerto por modelo (router vs lane bajo demanda) | — |
| `extensions/miniv-request-governor.ts` | poda requests antes de enviarlas (74/74 aceptadas en el audit; solo 2 podas de 4.5 KB) | — |
| `extensions/miniv-action-guard.ts` + `lib/miniv-action-guard-core.ts` | guardrails del agente: `LOOP_GUARD_TRIPPED`, `HANDOFF_REQUIRED`, `ARTIFACT_PROGRESS_GUARD` | `maxIdenticalSession=5`, `maxToolCallsPerTurn=60`, `maxBashCallsPerTurn=24`, `advisoryAt=45` |
| `extensions/miniv-session-ledger.ts` | ledger de sesión (turnos, `cacheRead`, `isError`) para auditorías | — |

El smoke diario (`miniv-daily-smoke`) se retiró en 0.4.1: era *token-free* pero duplicaba el watchdog (cada 2 min) y el
healthcheck (cada 5 min), y fallaba de forma permanente por un umbral de disco ya conocido. Los checks mecánicos del
stack viven en `ops/systemd/`.

## Ajustes del cliente que evitaron muertes de sesión
```json
// ~/.pi-dev/settings.json
{ "retry": { "maxRetries": 2 } }
// ~/.pi-dev/models.json  (la entrada de la lane)
{ "example-chat-q4": { "contextWindow": 131072 } }
```
* `retry.maxRetries=0` (venía así) hacía letal un `UND_ERR_SOCKET` transitorio.
* `contextWindow=65536` con una lane que sirve 131072 compactaba antes y más veces: 12.383 tokens a 23 tok/s = 15 min.

## Auditoría: cómo contar guardrails
Cuenta `toolResult isError=true` en el JSONL de sesión, no banners (`LOOP_GUARD_TRIPPED` impreso) ni compactaciones.
En el audit: 10 líneas crudas → 0 bloqueos reales (sesión A) y 4 reales en 1 turno (sesión B). Y `cacheRead=0` es una
señal de investigación, no un veredicto causal: correlaciónalo con la evicción del prompt cache en el journal del router.

## Instalación
Copia `extensions/*.ts` a `~/.pi-dev/extensions/` (o al directorio de extensiones de tu instalación) y `lib/` junto a
ellos; ajusta las constantes de proveedor/puerto al inicio de `miniv-selector.ts`.
