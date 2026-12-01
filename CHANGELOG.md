# Changelog

## 0.1.0 — 2026-12-01

Primera publicación consolidada del stack local de inferencia de MiniV.

### Motor
- Serie de 5 parches sobre `TheTom/llama-cpp-turboquant@fca3093c`: endpoint paralelo de decisión (`--decision-seqs`),
  corrección de reserva de salida, no-LRU de modelos cargándose, 503 retryable en cambio bloqueado por `models_max`,
  protección de streams activos frente a LRU.
- `engine/build.sh` con los flags de producción (Vulkan ON, AVX family OFF, native ON, curl OFF, UI prebuilt embebida).

### Router y Model Operator
- Presets INI plantilla (`default-35b-moe-q6`, `example-27b-dense-q4`), plantillas de chat, schemas JSON, smoke.
- Clase de lanes bajo demanda `miniv-flash-next@` con custodia exclusiva de GPU, preflight, `recover-orphan`.
- Ops sin LLM: watchdog (2 min), healthcheck (5 min), usage snapshot (1 h), lane scorecard (1 d), Health API `:8788`.
- Drop-in `zz-cache-ram.conf` (`--cache-ram 4096 --decision-seqs 12`) y envelope de lane `RuntimeMaxUSec=4h`.

### Installer
- Hardening del `uninstall.sh`: `--help` real, opción desconocida → rc=2, se niega (rc=3) si el stack no está instalado en `$PREFIX`
  (salvo `--force`), no toca `wiki-llm.service`/`local-librarian-mcp.service` ajenas, **restaura los backups `.bak-<ts>`**
  que hizo el installer y solo borra symlinks que apunten a `$PREFIX`. `--version` del motor capturado de stderr.
- `install.sh` (Linux/macOS) en un comando, con `--dry-run`, `--lanes`, `--wiki-llm`, `--librarian`.
- `install.ps1` (Windows): build Vulkan + tarea de logon + `start-router.cmd`.
- `scripts/uninstall.sh`, `scripts/verify-sanitized.py` (gate anti-fugas).

### Recetas y documentación
- Recetas medidas: default MoE Q6 (48.0 tok/s), lane de chat Q4 (23.6 tok/s), A/B `-ub`, contexto largo.
- Lecciones 2026-11-30/12-01: evicción de prompt cache, guardrails, runtime de lane, health checks sin LLM.
- Opcionales: Wiki-LLM (MkDocs) y Local Librarian MCP (launcher). Integraciones Pi/Hermes.
