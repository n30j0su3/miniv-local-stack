# Arquitectura

```
            ┌────────────────────────── host (una GPU / memoria unificada) ──────────────────────────┐
 clientes   │  Pi · Hermes · OpenAI-compatible (127.0.0.1:9161)                                  │
 (agentes)  │        │                                                                                   │
            │        ▼                                                                                   │
            │  ┌──────────────────── MiniV Router (llama-server parcheado) ───────────────────┐      │
            │  │ --models-preset router/miniv-router-models.ini  (alias → modelo + flags)     │      │
            │  │ --models-max 1 --parallel 1  ·  TurboQuant KV  ·  --cache-ram 4096          │      │
            │  │ parches: sin LRU de modelos cargándose / con streams activos · 503 retryable │      │
            │  │ endpoint --decision-seqs (JSON schemas en router/jev-schemas/)               │      │
            │  └───────────────┬───────────────────────────────────────────────────────────────┘      │
            │                  │ GPU exclusiva (una residente a la vez)                               │
            │  ┌───────────────┴──────────────┐        ┌─────────────────────────────────────────┐  │
            │  │ modelo por defecto (128K)    │   ó    │ lane bajo demanda  miniv-flash-next@X  │  │
            │  │ load-on-startup = true       │        │ custodia: router stopped ⇄ lane up    │  │
            │  └──────────────────────────────┘        └─────────────────────────────────────────┘  │
            │                                                                                             │
            │  Model Operator (sin LLM): watchdog 2′ · healthcheck 5′ · usage 1h · scorecard 1d · Health API │
            │  :8788 · smoke                                                                                      │
            └─────────────────────────────────────────────────────────────────────────────────────────┘
```

## Componentes y contratos

### Motor (`engine/`)
`llama-server` del fork TurboQuant en el commit fijado + la serie MiniV (5 parches). Contratos que usan los demás
componentes: `--models-preset`, `--models-max`, `--cache-ram`, `--cache-reuse`, `--decision-seqs`, `--reasoning-budget`,
`--spec-type draft-mtp`, y los parches de servidor (no-LRU durante carga / streams activos, 503 retryable).
Ver `engine/README.md`.

### Router (`router/`)
Un proceso, muchos alias. El INI tiene una sección `[*]` (defaults) y una por alias. Flags que importan:

* `load-on-startup = true` en **un solo** alias (el default); los demás se cargan al primer request.
* `ctx-size`, `batch-size`, `ubatch-size`, `threads`, `cache-type-k/v`, `cache-reuse`, `flash-attn`.
* `reasoning-budget` + `reasoning-budget-message`: al agotar el presupuesto se inyecta un mensaje "produce el
  entregable", no silencio.
* `chat-template-file`: plantillas ajustadas en `router/templates/` (algunos merges necesitan la plantilla corregida).

Clientes: `/v1/models` lista aliases con `status.value` (`loaded`, `loading`, …); `/props?autoload=false`; `/slots`;
`/health`. Cambiar de modelo = usar otro alias en `model` (el router descarga el anterior si no hay streams activos).

### Lanes bajo demanda (`lanes/`)
Para modelos que no deben convivir con el router. La clase `miniv-flash-next@<lane>`:

1. `ExecStartPre=miniv-flash-preflight <lane>` — valida modelo/flags de la lane antes de tocar la GPU.
2. `ExecStartPre=miniv-flash-custody acquire` — toma el **lock de custodia** (`~/.cache/miniv-router-maintenance.lock`
   + estado en `/run/user/<uid>/…`), **detiene el router** de forma ordenada (espera idle), registra dependientes.
3. `ExecStart=miniv-start-lane <lane>` — arranca `llama-server` con los flags de `lanes/config/miniv-lanes.json`.
4. `ExecStopPost=miniv-flash-custody release` — libera la GPU y **restaura el router**.
5. Drop-in por lane: envelope `MemoryMax` / `TasksMax` / `RuntimeMaxUSec` (dead-man: la lane no puede quedarse la GPU para siempre).

El lock es **fail-closed**: si existe, watchdog y ventanas de mantenimiento se detienen. Un lock huérfano (reboot
con la lane activa) se recupera con `miniv-flash-custody recover-orphan` (recibo con `boot_id` + backup), nunca
borrándolo a mano.

### Model Operator (`ops/`)
Todos **sin LLM** (scripts puros). Unidades `systemd --user` en `ops/systemd/`:

| Unidad | Cadencia | Qué hace |
|---|---|---|
| `miniv-router.service` | siempre | el router; drop-in `zz-cache-ram.conf` fija los flags de producción |
| `miniv-router-healthcheck.timer` | 5 min | `/health` + `/v1/models`; stdout vacío = ok (silent) |
| `miniv-router-watchdog.timer` | 2 min | *truth*: salud real, estado del modelo, recuperación de contenido; solo entonces corre el smoke real |
| `miniv-router-usage-snapshot.timer` | 1 h | métricas de uso (24 h) desde la API del router |
| `miniv-lane-scorecard.timer` | 1 d (con `--lanes`) | scorecard por lane |
| `miniv-health-api.service` | `:8788` | una URL con el estado de todo el stack |

Drop-ins orden alfabético: si añades otro `ExecStart=`, debe ser `zz-*` y repetir **todos** los flags (un `ExecStart=`
vacío seguido del completo).

### Integraciones (`integrations/`)
* **Pi** (`integrations/pi/`): `miniv-selector` (elige lane/puerto por modelo), `miniv-request-governor` (poda de
  requests), `miniv-action-guard` (guardrails de agente: `LOOP_GUARD`, `HANDOFF_REQUIRED`, `ARTIFACT_PROGRESS`),
  `miniv-session-ledger`. Ajustes que funcionaron: `retry.maxRetries=2`, `contextWindow=131072`, límites 5/60/24.
* **Hermes** (`integrations/hermes/`): `miniv-model` (cambia el modelo por defecto de un perfil editando su config).
  Regla: **los health checks mecánicos van como `no_agent` + script** (`docs/mechanical-healthchecks.md`).

### Opcionales (`optional/`)
* **Wiki-LLM**: MkDocs + Material servido en `127.0.0.1:9120` (venv dentro de `wiki/.venv`).
* **Local Librarian MCP**: launcher de una fachada MCP de solo lectura sobre un índice local de documentos; requiere
  el plugin `local_librarian` bajo `$HERMES_HOME/plugins/`.

## Restricciones de diseño que vienen de incidentes

* **Una residente a la vez.** Memoria unificada es el recurso; `--models-max 1` y custodia exclusiva evitan
  `ErrorDeviceLost` y OOM del driver.
* **El prompt cache es el bien más caro.** Un turno de 105K tokens ≈ 519 MiB por entrada; cada request auxiliar
  puede desalojarlo. Por eso: `cache-ram 4096`, sin LLM en checks mecánicos, y el smoke real solo en recuperación.
* **`rc` no es evidencia.** Ventanas de benchmark y unidades pueden terminar "verde" sin artefacto; cada fase escribe
  su propio resumen (`cmp_summary`) y se valida desde él.
* **Fail-closed antes de reiniciar.** Lock/lease/slot ocupado ⇒ no se actúa; dos chequeos idle consecutivos.
