<img src="docs/assets/hero.svg" alt="MiniV Local Stack — motor de inferencia local para agentes de código y chat de contexto largo, un proyecto de FreakingJSON" width="100%">

# MiniV Local Stack

**Tu motor de inferencia local para agentes de código y chat de contexto largo — en un comando, sin nube y sin telemetría.**

Un proyecto de **[FreakingJSON](https://freakingjson.com)** · [v0.4.1](https://github.com/n30j0su3/miniv-local-stack/releases/latest) · [MIT](LICENSE) · Linux · macOS · Windows

[Resumen](#resumen-en-30-segundos) · [Inicio rápido](#inicio-rápido) · [Recetas medidas](recipes/README.md) · [Documentación](docs/) · [English](#english-summary)

## Resumen en 30 segundos

- **Qué es:** un stack local de inferencia en tres piezas — `llama.cpp` (fork TurboQuant + 5 parches propios), un **router
  multi-modelo** en `127.0.0.1:9161` (un alias por modelo, sin reiniciar nada para cambiar) y un **Model Operator** que lo
  mantiene vivo y barato: watchdog, healthchecks mecánicos sin LLM, snapshot de uso y lanes bajo demanda con GPU exclusiva.
- **Para quién:** quien corre agentes de código (Pi, Hermes, OpenCode, cualquier cliente OpenAI-compatible) o chat de contexto
  largo **en su propia máquina** — memoria unificada o GPU con VRAM suficiente. Los GGUF los pones tú; no se descarga nada.
- **Qué obtienes:** un comando por S.O. que compila el motor con los flags medidos en producción, instala el router, el
  **Command Center** en `http://127.0.0.1:8788` (KPIs reales, servicios, journal, runbooks) y las guardias que evitan los
  incidentes que ya vivimos por ti ([¿por qué estos ajustes?](#por-qué-estos-ajustes-lo-que-duele-sin-ellos)).
- **Requisitos:** `git`, `cmake ≥ 3.21`, toolchain C/C++, SDK/headers Vulkan (el installer instala los paquetes) y una GPU con
  driver Vulkan 1.3+ — o `--backend cpu`. El motor se compila en tu máquina: ~10–20 min.
- **Estado:** **v0.4.1** — probado en producción en el host de referencia (Linux, AMD Radeon 8050S, 64 GB UMA, RADV Vulkan) y
  verificado end-to-end en CPU desde un clone limpio. Windows y macOS traen installer, **aún no verificados en hardware**
  ([Estado por plataforma](#estado-por-plataforma)).

## Inicio rápido

**1) Instala** (compila el motor; en Linux arranca el router y espera a `/health`):

```bash
# Linux / macOS
curl -fsSL https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.sh | bash
```

```powershell
# Windows 10/11 (PowerShell como administrador)
powershell -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/n30j0su3/miniv-local-stack/main/install.ps1 | iex"
```

**2) Apunta el preset a tu modelo** — edita la ruta del `.gguf` del alias `default-35b-moe-q6` y reinicia el router:

```bash
nano ~/.local/share/miniv-stack/router/miniv-router-models.ini    # Linux / macOS
# Windows: %LOCALAPPDATA%\miniv-stack\router\miniv-router-models.ini
systemctl --user restart miniv-router                             # Linux (Windows: start-router.cmd)
```

**3) Prueba** — tu cliente OpenAI-compatible apunta a `http://127.0.0.1:9161/v1`:

```bash
curl -s http://127.0.0.1:9161/v1/models | head -c 400; echo
curl http://127.0.0.1:9161/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"default-35b-moe-q6","messages":[{"role":"user","content":"hola"}]}'
~/.local/bin/miniv-router-smoke                                      # /health, /props, /v1/models por alias
```

Abre **http://127.0.0.1:8788** para el Command Center. Opcionales del installer: `--lanes` (lanes bajo demanda con custodia
exclusiva de GPU) · `--wiki-llm` (Wiki-LLM en `:9120`) · `--librarian` (Local Librarian MCP) · `--models-dir DIR` ·
`--no-build` · `--no-start` · `--dry-run` · `--help`.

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

Actualización de guardas: [calibración provisional de memoria y límites de la evidencia](docs/lessons-2026-12-10.md). El piloto no certifica una receta ni modifica los resultados históricos.

Fiabilidad del arnés: [errores locales, custodia y fallos del controlador](docs/native-controller-failure-domains.md). Contener y restaurar una ejecución no equivale a completar la tarea ni a certificar el modelo.

## Instalación (detalle)

Requisitos: `git`, `cmake ≥ 3.21`, toolchain C/C++, Vulkan SDK/headers (Linux: `libvulkan-dev` + `glslang`; el
installer instala los paquetes en apt/dnf/pacman/zypper/brew) y una GPU con driver Vulkan 1.3+. Archivos GGUF los
pones tú (no se descarga nada).


Con todo lo opcional: `... | bash -s -- --models-dir ~/models --lanes --wiki-llm --librarian`.

El installer renderiza todas las rutas de la configuración para tu host (`__MINIV_STACK_HOME__` → `~/.local/share/miniv-stack`,
`__MINIV_MODELS_DIR__` → `~/models/gguf`, `__HOME__` → tu home), hace backup de unidades existentes (`.bak-<ts>`) y no
pisa tu `miniv-router-models.ini` en reinstalaciones. Desinstalar: `scripts/uninstall.sh [--purge]`.

### Detección de hardware → build recomendado (`--backend auto`, default)

Antes de compilar, el installer ejecuta `scripts/detect_hardware.py` (**read-only**, solo stdlib: `/sys`, `lspci`,
`vulkaninfo`, `nvidia-smi`, `sysctl`) y **te muestra la recomendación con sus razones**; en terminal interactiva pide
confirmar `[Y/n]`. Puedes forzar cualquier backend con `--backend vulkan|cuda|metal|cpu`. También puedes ver solo el
diagnóstico: `python3 scripts/detect_hardware.py` (o `--json`, `--backend`).

| Hardware detectado | Build recomendado | Estado en este repo |
|---|---|---|
| AMD (RADV) o Intel (ANV) con ICD Vulkan | `vulkan` | ✅ **oficial**: AMD Radeon 8050S + RADV es el host de referencia medido (`recipes/`). Intel: soportado, no medido |
| NVIDIA + toolkit CUDA (`nvcc`) | `cuda` (`-DGGML_CUDA=ON`) | soportado, **no medido por nosotros**; alternativa `vulkan` vía el ICD de NVIDIA |
| NVIDIA solo driver + ICD Vulkan | `vulkan` | soportado, no medido |
| Apple Silicon | `metal` (`-DGGML_METAL=ON`) | experimental, no verificado |
| Sin GPU usable / solo lavapipe / driver NVIDIA sin ICD ni nvcc | `cpu` | ✅ verificado end-to-end desde un clone limpio |

Windows hace la misma detección con WMI (`Win32_VideoController`) + `nvcc` en `install.ps1 -Backend auto|vulkan|cuda|cpu`.
Los datos detectados quedan en `<prefix>/state/build-info.json` (sin rutas privadas) y se muestran en el Command Center.

### Estado por plataforma

| Plataforma | Installer | Verificado |
|---|---|---|
| Linux (systemd, Vulkan) | `install.sh` | ✅ producción en host de referencia (Vulkan). En un segundo host Linux sin SDK Vulkan se verificó end-to-end desde un clone limpio: clone del fork, `git am` de los 5 parches, build `--backend cpu` con UI, instalación de 64 archivos/19 units, `--help` del binario con `--decision-seqs`, y uninstall completo (incluida restauración de unidades ajenas respaldadas). El build Vulkan desde cero en host limpio sigue pendiente |
| Windows 10/11 (Vulkan) | `install.ps1` (tarea de logon, `start-router.cmd`) | ⚠️ no verificado en hardware — reporta |
| macOS (Metal experimental / Vulkan+MoltenVK) | `install.sh --backend metal` | ⚠️ no verificado en hardware — reporta |
| Linux/Windows NVIDIA con CUDA toolkit | `install.sh --backend cuda` / `install.ps1 -Backend cuda` | ⚠️ build cableado (`-DGGML_CUDA=ON`), no medido en GPU NVIDIA — reporta |
| Cualquier Linux x86_64 (CPU) | `install.sh --backend cpu` | ✅ verificado end-to-end desde clone limpio (segundo host, sin SDK Vulkan) |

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
scripts/detect_hardware.py    detección read-only → build        scripts/enable-control.sh    opt-in del control del Command Center
engine/patches/               5 parches del motor (git am)       engine/build.sh              build standalone (vulkan|cuda|metal|cpu)
router/                       presets INI, plantillas de chat,    bin/llama-server-miniv       launcher del motor
                              schemas JSON, smoke
lanes/                        clase miniv-flash-next@ (custodia   lanes/bin/miniv-flash-custody lock + recover-orphan
                              GPU exclusiva), preflight, tests
ops/                          watchdog, healthcheck, Health API,  ops/systemd/                unidades y timers (plantillas)
                              usage snapshot, scorecard          ops/ui/miniv-stack-home.html  Command Center (SPA, sin CDN)
recipes/                      recetas medidas                    ops/tests scripts/tests      suites aisladas (40 tests, HOME/prefix en /tmp)
docs/                         arquitectura, operación, troubleshooting, lecciones
integrations/                 Pi (selector, governor, action      optional/                    Wiki-LLM, Local Librarian MCP
                              guard, session ledger), Hermes
```

## Command Center (SPA) y Health API

`http://127.0.0.1:8788/` — servido por la Health API v2 (`ops/bin/miniv-health-api.py`, unidad `miniv-health-api.service`,
solo `127.0.0.1`). KPIs live del router (decode/prefill tok/s, modelos cargados, slots), sparkline, presets, unidades
systemd con reinicios, guardas de reinicio (lock / lease / slot ocupado), host y build instalado, journal acotado y
runbooks del prefix. Todo sale de `/api/status` (router `/health`, `/props`, `/v1/models`, `/slots`, `/metrics`; nada simulado);
ES/EN; sin CDN ni recursos remotos; `escapeHtml` en todo valor interpolado.

Diseñado como el **panel frontal de la máquina** (`PRODUCT.md`, `DESIGN.md`): franja de estado con LEDs, teclas de función
(1–6 en el teclado, vista actual en el hash de la URL `#/router`, `#/services`…) en una columna **fija** mientras el
contenido hace scroll, y una sola vista visible a la vez. La vista Panel responde primero a «¿está sano el stack y, si
no, qué hago?»: alertas arriba (con salto a la vista que lo resuelve), contadores de 7 segmentos (modelos cargados,
decode tok/s, slots ocupados, prefill tok/s), medidores LED de RAM/VRAM, traza de decode y la tabla de unidades.

Las seis vistas: **Panel**, **Router & modelos** (presets, slots, y el reinicio guardado con su circuito de guardas
lock / lease / slot), **Servicios & lanes** (todas las unidades systemd --user del stack con estado, reinicios, probe
y acciones iniciar / parar / reiniciar / limpiar failed cuando el control está ON), **Journal** (acotado, por unidad),
**Host & build** y **Runbooks & recetas** (la receta activa leída de systemd — binario compilado + flags que corre el
router ahora — más `recipes/*.md` y `docs/*.md` renderizados en el panel).

**Administrable por opt-in, fail-closed.** Por defecto la API es read-only. Para habilitar las acciones (reiniciar
router, smoke, start / stop / restart / reset-failed de servicios, timers y lanes) desde el panel:

```bash
bash scripts/enable-control.sh            # crea SOLO el drop-in miniv-health-api.service.d/control.conf (MINIV_STACK_ALLOW_CONTROL=1) y reinicia esa unidad
cat ~/.local/share/miniv-stack/state/admin.token   # pégalo en el panel (se guarda en localStorage de ese navegador)
bash scripts/enable-control.sh --disable  # vuelve a read-only
```

Sin token (`X-Miniv-Token`) la API responde `403`. El reinicio del router se rechaza con `409` si hay lock de
mantenimiento, lease del selector o un slot procesando, y exige **dos chequeos idle consecutivos** antes de actuar.

**Acceso desde la LAN (opt-in).** La API escucha solo en `127.0.0.1`. Para abrir el panel a tu LAN (p. ej. QA desde
otro equipo) añade un drop-in con `MINIV_HEALTH_BIND` (IP LAN o `0.0.0.0`). Todo equipo que llegue al puerto verá el
panel y el journal acotado, así que mantén el control apagado salvo que uses el token:

```bash
mkdir -p ~/.config/systemd/user/miniv-health-api.service.d
printf '[Service]\nEnvironment=MINIV_HEALTH_BIND=0.0.0.0\n' > ~/.config/systemd/user/miniv-health-api.service.d/bind.conf
systemctl --user daemon-reload && systemctl --user restart miniv-health-api.service   # solo esta unidad; el router no se toca
```

**QA aislado sin tocar tu instalación real** (prefix/HOME/puertos temporales; `--no-engine` instala solo el
control-plane: SPA + Health API + unidades, sin compilar ni arrancar nada). Con tu bus de usuario normal la API
lee el estado real de systemd/journal del host, siempre en modo read-only:

```bash
git clone https://github.com/n30j0su3/miniv-local-stack /tmp/miniv-qa-src && cd /tmp/miniv-qa-src
mkdir -p /tmp/miniv-qa-home /tmp/miniv-qa-run
HOME=/tmp/miniv-qa-home XDG_RUNTIME_DIR=/tmp/miniv-qa-run bash install.sh --prefix /tmp/miniv-qa --models-dir /tmp/miniv-qa-models \
  --backend cpu --no-engine --no-deps --no-start
MINIV_STACK_HOME=/tmp/miniv-qa MINIV_HEALTH_PORT=18788 MINIV_HEALTH_BIND=0.0.0.0 python3 /tmp/miniv-qa/bin/miniv-health-api.py
# abrir http://<ip-lan>:18788/  · cerrar: fuser -k 18788/tcp && rm -rf /tmp/miniv-qa /tmp/miniv-qa-home /tmp/miniv-qa-run /tmp/miniv-qa-src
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

Tests (todos aislados: `HOME`, prefix y puertos temporales bajo `/tmp`, systemctl/journal falsos; nunca tocan tu stack):

```bash
HOME=/tmp/x python3 -m unittest ops.tests.test_health_api ops.tests.test_stack_home_static scripts.tests.test_detect_hardware lanes.tests.test_miniv_lane_status
python3 scripts/verify-sanitized.py        # gate pre-publish: rutas privadas, hosts, IPs, credenciales, nombres internos
```

## English (summary)

MiniV Local Stack (by [FreakingJSON](https://freakingjson.com)) = patched `llama.cpp` (TurboQuant fork + 5 production
patches) + multi-model router presets + the Model Operator scripts that keep it healthy without spending a single LLM token (watchdog, non-LLM healthchecks,
usage snapshots, exclusive-GPU on-demand lanes). One-command installers for Linux/macOS (`install.sh`) and Windows
(`install.ps1`); optional measured recipes, Pi/Hermes integrations, Local Librarian MCP and Wiki-LLM. Everything in
`docs/` comes from production incidents and their root causes (prompt-cache eviction, LRU evicting loading models,
over-strict agent guardrails, 100-min lane runtime cap, LLM-based health checks evicting caches).

---

**MiniV Local Stack** es un proyecto de [FreakingJSON](https://freakingjson.com) · MIT · hecho en producción, documentado incidente a incidente.

## Licencia

MIT (ver `LICENSE`). El motor es llama.cpp / fork TurboQuant bajo su propia licencia MIT; este repositorio solo
distribuye parches, configuración y scripts (el installer clona y compila upstream en tu máquina). Componentes
opcionales de terceros conservan su licencia: MkDocs (BSD-3-Clause) y MkDocs Material (MIT) se instalan desde PyPI
para Wiki-LLM. Las extensiones de Pi en `integrations/pi` son código original bajo esta misma licencia MIT. Los
modelos GGUF no están incluidos y cada uno tiene su propia licencia.
