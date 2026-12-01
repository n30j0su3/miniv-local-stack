# MiniV Local Stack

Motor de inferencia local **llama.cpp (fork TurboQuant) + MiniV Router + Model Operator**, con instalación en
**un comando por S.O.** y todo lo aprendido operándolo en producción (fixes, causas raíz, recetas medidas, guardrails).

> Estado: **v0.1.0** — probado en producción en el host de referencia (Linux, AMD Ryzen AI Max 385 / Radeon 8050S,
> 64 GB UMA, RADV Vulkan). Windows y macOS: instaladores incluidos, **aún no verificados en hardware** (ver
> [Estado por plataforma](#estado-por-plataforma)). El motor se compila en tu máquina (~10–20 min).

```
Linux / macOS
curl -fsSL https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.sh | bash

Windows (PowerShell como administrador)
powershell -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.ps1 | iex"
```

Opcionales: `--lanes` (lanes bajo demanda con custodia exclusiva de GPU) · `--wiki-llm` (Wiki-LLM en `:9120`) ·
`--librarian` (Local Librarian MCP) · `--models-dir DIR` · `--no-build` · `--no-start` · `--dry-run` · `--help`.

---

## ¿Qué es?

Un **stack local de inferencia** para agentes de código y chat de contexto largo, en una sola máquina con memoria
unificada o una GPU con VRAM suficiente. Tres piezas:

1. **Motor** — [TheTom/llama-cpp-turboquant](https://github.com/TheTom/llama-cpp-turboquant) (KV cache TurboQuant,
   presets multi-modelo, reasoning budget, MTP draft) en un commit fijo **+ 5 parches propios** que lo convierten en
   un router de producción para agentes (`engine/`). Se compila con los flags medidos en producción.
2. **MiniV Router** — un solo `llama-server` en `127.0.0.1:9161` con `--models-preset` (un archivo INI, un alias por
   modelo, `models-max 1`): los clientes cambian de modelo por *alias* sin reiniciar nada
   (`router/miniv-router-models.ini.template`). Incluye plantillas de chat, schemas JSON del endpoint de decisión y
   el smoke.
3. **Model Operator** — el conjunto operativo que mantiene el router *vivo y barato*: watchdog de verdad cada 2 min,
   healthcheck **sin LLM** cada 5 min, snapshot de uso por hora, scorecard por lane, Health API en `:8788`, y las
   **lanes bajo demanda** con custodia exclusiva de GPU (`lanes/`, `ops/`).

Opcional: **recetas medidas** (`recipes/`), **Pi/Hermes integrations** (`integrations/`), **Local Librarian MCP** y
**Wiki-LLM** (`optional/`), cada uno con su explicación.

## ¿Por qué estos ajustes? (lo que duele sin ellos)

| Sin el ajuste | Síntoma observada en producción | Ajuste |
|---|---|---|
| Sin parches 3–5 del motor | `EngineDied` al arrancar; sesiones largas perdían su modelo y su prompt cache ante una request externa corta | nunca desalojar un modelo cargándose ni uno con streams activos |
| `--cache-ram 2048` | `cacheRead=0` y re-prefill de 105K tokens (3–20 min por turno) cuando llegaban requests auxiliares | `--cache-ram 4096` (drop-in `zz-cache-ram.conf`) |
| `models_max` bloquea el cambio | 500 / colas infinitas en el cliente | **503 retryable** (parche 4) |
| Health check *agéntico* | un turno LLM de ~1.028 tokens cada 5 min × 20.761 ejecuciones desalojando caches | checks **mecánicos** (`no_agent` + script), ver `docs/mechanical-healthchecks.md` |
| `RuntimeMaxSec=100 min` en la lane | `Service reached runtime time limit` con sesión activa | `RuntimeMaxUSec=4h` + envelope `MemoryMax/TasksMax` |
| Guardrails muy estrictos en el agente | `LOOP_GUARD_TRIPPED`/`HANDOFF_REQUIRED` en iteraciones legítimas | límites 5/60/24 (idénticas/tool calls/bash por turno) |
| `retry.maxRetries=0` | `UND_ERR_SOCKET` mataba la sesión ante un error transitorio | `2` reintentos; `contextWindow` 65536 → 131072 |

Detalles y evidencia en [`docs/lessons-2026-11-30.md`](docs/lessons-2026-11-30.md) y [`docs/operations.md`](docs/operations.md).

## Instalación

Requisitos: `git`, `cmake ≥ 3.21`, toolchain C/C++, Vulkan SDK/headers (Linux: `libvulkan-dev` + `glslang`; el
installer instala los paquetes en apt/dnf/pacman/zypper/brew) y una GPU con driver Vulkan 1.3+. Archivos GGUF los
pones tú (no se descarga nada).

```bash
# 1) instalar (compila el motor; en Linux arranca el router y espera /health)
curl -fsSL https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.sh | bash

# 2) apuntar el preset a tu modelo (ruta del .gguf) y reiniciar
edit ~/.local/share/miniv-stack/router/miniv-router-models.ini
systemctl --user restart miniv-router

# 3) probar
curl -s http://127.0.0.1:9161/v1/models | head -c 400; echo
curl http://127.0.0.1:9161/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"default-35b-moe-q6","messages":[{"role":"user","content":"hola"}]}'
~/.local/bin/miniv-router-smoke
```

Con todo lo opcional: `... | bash -s -- --models-dir ~/models --lanes --wiki-llm --librarian`.

El installer renderiza todas las rutas de la configuración para tu host (`__MINIV_STACK_HOME__` → `~/.local/share/miniv-stack`,
`__MINIV_MODELS_DIR__` → `~/models/gguf`, `__HOME__` → tu home), hace backup de unidades existentes (`.bak-<ts>`) y no
pisa tu `miniv-router-models.ini` en reinstalaciones. Desinstalar: `scripts/uninstall.sh [--purge]`.

### Estado por plataforma

| Plataforma | Installer | Verificado |
|---|---|---|
| Linux (systemd, Vulkan) | `install.sh` | ✅ producción en host de referencia (Vulkan). En un segundo host Linux sin SDK Vulkan se verificó end-to-end desde un clone limpio: clone del fork, `git am` de los 5 parches, build `--backend cpu` con UI, instalación de 64 archivos/19 units, `--help` del binario con `--decision-seqs`, y uninstall completo (incluida restauración de unidades ajenas respaldadas). El build Vulkan desde cero en host limpio sigue pendiente |
| Windows 10/11 (Vulkan) | `install.ps1` (tarea de logon, `start-router.cmd`) | ⚠️ no verificado en hardware — reporta |
| macOS (Metal experimental / Vulkan+MoltenVK) | `install.sh --backend metal` | ⚠️ no verificado en hardware — reporta |

## Recetas medidas (`recipes/`)

Cada receta es un preset completo + los números obtenidos con él en el host de referencia (desde recibos, no
estimaciones): [`recipes/README.md`](recipes/README.md).

* **Default 35B-A3B MoE Q6_K + MTP, 128K** — decode 48.0 tok/s, prefill 294 tok/s, suelo ≈1.50 s + 3.7 ms/tok; real-work 203 s / 11 turnos.
* **Lane de chat Q4_K_XL bajo demanda** — decode 23.6 tok/s, prefill 140 tok/s, cold start 71.4 s; `-ub 512` gana en prefill (pp4096 309.4 vs 291.7 tok/s).
* **Contexto largo** — probe Pi 30.285 → 34.605 tokens, needle recuperado, `truncated=0`, `cacheRead 35.708`, 459 s.

## Layout

```
install.sh / install.ps1      bootstrap en un comando            scripts/install-common.sh   installer real
scripts/uninstall.sh          desinstalador                      scripts/verify-sanitized.py  gate anti-fugas (pre-publish)
engine/patches/               5 parches del motor (git am)       engine/build.sh              build standalone
router/                       presets INI, plantillas de chat,    bin/llama-server-miniv       launcher del motor
                              schemas JSON, smoke
lanes/                        clase miniv-flash-next@ (custodia   lanes/bin/miniv-flash-custody lock + recover-orphan
                              GPU exclusiva), preflight, tests
ops/                          watchdog, healthcheck, Health API,  ops/systemd/                unidades y timers (plantillas)
                              usage snapshot, scorecard
recipes/                      recetas medidas                    docs/                        arquitectura, operación, troubleshooting, lecciones
integrations/                 Pi (selector, governor, action      optional/                    Wiki-LLM, Local Librarian MCP
                              guard, session ledger), Hermes
```

## Operación rápida

```bash
systemctl --user status miniv-router miniv-router-watchdog.timer     # estado
journalctl --user -u miniv-router.service -f                        # logs
~/.local/bin/miniv-router-smoke                                      # /health, /props, /v1/models por alias
systemctl --user start miniv-lane@<lane>        # (con --lanes) detiene el router, toma la GPU, arranca la lane
systemctl --user stop  miniv-lane@<lane>        # libera la custodia y restaura el router
miniv-flash-custody status                      # quién tiene la GPU; recover-orphan si un lock sobrevive a un reboot
```

Reglas que aprendimos por las malas: **no reiniciar el router con tráfico activo** (esperar dos chequeos idle),
**un lock `~/.cache/miniv-router-maintenance.lock` bloquea el watchdog** (limpiar con `recover-orphan`, nunca a mano),
y **cada fase custom de benchmark escribe su propio `cmp_summary`** — `rc` de una unidad no es evidencia.

## English (summary)

MiniV Local Stack = patched `llama.cpp` (TurboQuant fork + 5 production patches) + multi-model router presets +
the Model Operator scripts that keep it healthy without spending a single LLM token (watchdog, non-LLM healthchecks,
usage snapshots, exclusive-GPU on-demand lanes). One-command installers for Linux/macOS (`install.sh`) and Windows
(`install.ps1`); optional measured recipes, Pi/Hermes integrations, Local Librarian MCP and Wiki-LLM. Everything in
`docs/` comes from production incidents and their root causes (prompt-cache eviction, LRU evicting loading models,
over-strict agent guardrails, 100-min lane runtime cap, LLM-based health checks evicting caches).

## Licencia

MIT (ver `LICENSE`). El motor es llama.cpp / fork TurboQuant bajo su propia licencia MIT; este repositorio solo
distribuye parches, configuración y scripts (el installer clona y compila upstream en tu máquina). Componentes
opcionales de terceros conservan su licencia: MkDocs (BSD-3-Clause) y MkDocs Material (MIT) se instalan desde PyPI
para Wiki-LLM. Las extensiones de Pi en `integrations/pi` son código original bajo esta misma licencia MIT. Los
modelos GGUF no están incluidos y cada uno tiene su propia licencia.
