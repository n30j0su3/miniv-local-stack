# Changelog

## Sin publicar (main)

### Lecciones 2026-12-16: renovación del catálogo con GPU real y una familia de pesos alternativos
- **`docs/lessons-2026-12-16.md`**: un runner sin entorno Vulkan mide CPU y lo disfraza de «capacidad del host»
  (precondición *fail-closed* con `--list-devices`); pasar formato no es ganar (cola dispuesta contra el lane
  certificado con SHA verificado y restauración por ventana); un candidato con rasgo propio no se retira sin preguntar;
  una familia de pesos distintos se registra con un *shim* de anclas contadas sobre el registrador intacto, capturando
  el fuente antes de que el motor lo recompile y ensayando el ciclo completo sobre copias inertes con controles
  negativos; un lane de contexto máximo prueba profundidad por encima del Fast; registrado ≠ cableado ≠ certificado;
  el arranque real cuesta el doble que el runner aislado; y la tabla de referencia de las seis lanes.
- **`recipes/low-vram-weights-lanes.md`**: tres variantes por peso (fast / ctx / max), flags, envoltura de memoria,
  registro gobernado, ciclo de vida de la unidad real antes del cableado y rollback por lane en orden inverso.

### Lecciones 2026-12-05: certificar una familia de lanes, custodia propia y evidencia adjudicada
- **`docs/lessons-2026-12-05.md`**: las variantes no heredan el recibo de la base (cada una paga lifecycle,
  selector/restore, calidad, artefacto y recibo compuesto); el nombre de una variante no es una mejora y ventanas
  distintas no son A/B; la batería fija `temperature=0`/`seed=42` (repetición no es varianza); dos rondas no son
  pass@1; un grader contaminado se adjudica reejecutando los mismos bytes en un entorno limpio; los recibos se validan
  en seco con SHA junto a cada referencia y el finalize es un diff mínimo; manifiestos con rutas relativas y clon
  fresco SHA-verificado; custodia por recibo de dueño (un NOOP rc0 no libera, la lease muerta se archiva), la
  compilación del artefacto generado como gate y la visión no es fuente para cifras.

### Lecciones 2026-12-04 (parte 2): intake de un modelo recién publicado
- **`docs/lessons-2026-12-04.md` §E**: un runtime se califica cargando el archivo (no por símbolos), cómo localizar el
  binario con soporte (lista de pre-releases por commit, no «latest release»), validación de cada flag y valor contra el
  `--help` del binario, números medidos de la puerta de carga en una APU con Vulkan, revisiones pineadas que desaparecen
  (comparar oid LFS y repinear), A/B de presupuesto de razonamiento con celda incompleta, y la puerta de modelos que
  queda apagada tras una sesión en una lane bajo demanda.

### Lecciones 2026-12-04: completar la tarea en vez de matarla por reloj; DSpark; promoción gobernada
- **`docs/lessons-2026-12-04.md`**: rondas supervisadas (sesión con contexto limpio + QA autoritativa, nota de relevo
  auto-suficiente, no retener la custodia entre rondas, proteger el último PASS), decodificación especulativa DSpark medida
  contra la receta actual (+26,5 % en batería, aceptación 0,73, barrido de profundidad 1–6, aguja de 122 k tokens),
  promoción gobernada `preflight → apply → verify → finalize` con rollback automático, y los escollos de herramienta.
- **`recipes/speculative-dspark.md`**: flags de DSpark, qué medir y en qué orden, números de referencia y el canario de
  ciclo de vida de una unidad real.

### Lecciones 2026-12-02: artefactos grandes con agentes locales + `scripts/artifact-qa.sh`
- **`scripts/artifact-qa.sh`**: QA headless autoritativo para HTML/Canvas/WebGL (Chrome headless + consola con GLSL + % de
  canvas con contenido; PASS/FAIL). Calibrado contra una referencia que renderiza y artefactos que fallaron en GPU real.
- **`docs/lessons-2026-12-02.md`**: por qué 0/9 lanes produjeron un artefacto funcional (presupuesto de salida vs
  razonamiento, `write` gigante descartado → bucle, `node --check` ≠ QA, entorno de prueba) y el fix de cada causa.
- **`integrations/pi/README.md`**: `maxTokens` por lane, escritura por partes y QA real antes de cerrar.

### README: resumen rápido, marca FreakingJSON e inicio rápido claro
- **Portada con imagen y marca.** Hero SVG original (`docs/assets/hero.svg`, sin recursos remotos ni librerías) con la
  paleta de FreakingJSON; el README abre con un **resumen en 30 segundos** (qué es / para quién / qué obtienes /
  requisitos / estado) y un **inicio rápido de 3 pasos** (instalar → apuntar el preset al `.gguf` → probar), antes de
  los detalles. El estado de la cabecera pasa de `v0.2.0` (obsoleto) a `v0.4.1`.
- **El gate `scripts/verify-sanitized.py` permite la marca pública FreakingJSON** (`freakingjson.com`); el resto de
  nombres internos, rutas privadas, IPs, hosts y credenciales siguen bloqueados. Sin cambios de código funcional.

## 0.4.1 — 2026-12-01

### Cierre: sin smoke diario, proyecto público
- **Fuera el smoke diario (`miniv-daily-smoke`).** Era *token-free* pero duplicaba el watchdog (cada 2 min) y el
  healthcheck (cada 5 min), y llevaba semanas fallando de forma permanente por un umbral de disco ya conocido (disco al
  89 % > 85 %): una unidad en `failed` cada día que nadie leía. Se retiran `integrations/pi/bin/miniv-daily-health`,
  `bin/miniv-daily-smoke` y sus unidades `systemd/`. Los checks mecánicos del stack siguen en `ops/systemd/`.
- El repositorio pasa a **público**: historial saneado (sin rutas privadas, IPs de LAN, secretos ni endpoints internos).

## 0.4.0 — 2026-12-01

### Command Center v7.1: servicios gestionables, recetas de modelos, nav fijo (feedback de QA)
- **Servicios & lanes gestiona servicios.** La Health API pasa a **2.1.0**: `/api/status` entrega `stack_units` (todas
  las unidades systemd --user del stack: servicios, timers, watchdogs, las `failed`), `control_units` (allowlist) y
  `recipe` (la orden que realmente corre `miniv-router.service`, leída de `ExecStart`: binario + flags + cwd). El
  panel lista cada unidad con estado, tipo, reinicios, desde, probe y acciones **Iniciar / Parar / Reiniciar** (+
  **Limpiar failed** para unidades en `failed`), con confirmación y la respuesta de la API en pantalla. Reglas que no
  cambian: la API nunca se reinicia a sí misma, el router solo por su camino guardado (lock / lease / slot / dos
  chequeos idle), plantillas `@` sin acciones, y todo deshabilitado (y rechazado con `403`) mientras el control esté OFF.
- **La vista "Guardas & control" desaparece** (no tenía uso para el usuario común): el circuito de guardas vive ahora
  junto al único botón que lo necesita (Router & modelos → Reinicio del router) y el token junto a las acciones
  (Servicios & lanes). Seis vistas: Panel, Router & modelos, Servicios & lanes, Journal, Host & build, Runbooks & recetas.
- **Recetas para correr los modelos.** Nueva vista **Runbooks & recetas**: *Receta activa* (comando real del router,
  copiable, con cwd), *Recetas* (`recipes/*.md`) y *Runbooks* (`docs/*.md`) renderizados en el panel con un Markdown
  mínimo y escapado (títulos, listas, tablas, bloques de código). Nuevo runbook `docs/run-llama-server.md`: dónde está el
  binario compilado, el launcher, forma A (presets INI, la del router) y forma B (un modelo con flags en la línea de
  comandos), flags por backend y cómo saber que arrancó bien.
- **Nav fijo.** La columna de teclas de función es `position: sticky` (también en móvil como tira horizontal), más ancha
  para que ninguna etiqueta se trunque, teclas con keycap numérico grabado, LED de atención alineado a la derecha y
  grupos con línea de grabado. Dígitos 1–6; un dígito fuera de rango no hace nada.
- Regresión estática ampliada (nav sticky + teclado = `VIEWS`, acciones de servicio gated por control, `mdLite()` escapa
  todo el texto, seis secciones). QA de navegador read-only sobre la instancia LAN: 56/56 checks, 0 errores de consola;
  auditoría de layout 18/18 (6 vistas × 3 viewports) sin clipping, solapes ni contraste < 4.5:1.

## 0.3.0 — 2026-12-01

### Command Center v7: panel frontal de la máquina
- `ops/ui/miniv-stack-home.html` rediseñado como un panel frontal de hardware (bezel grafito, wells, LEDs, VFD,
  contadores de 7 segmentos, teclas de función) siguiendo el método de diseño de la agencia (`PRODUCT.md`, `DESIGN.md`,
  `.impeccable/design.json`). Misma Health API, mismos datos reales; nada simulado.
- **Navegación arreglada:** enrutado estructural con hash (`#/panel`, `#/router`, `#/services`, `#/models`, `#/guards`,
  `#/journal`, `#/docs`), una sola vista visible (`hidden` + `[hidden]{display:none!important}`), teclas de función con
  LED de atención, dígitos 1–7 del teclado, foco visible y `prefers-reduced-motion`. Regresión estática que falla si
  vuelven dos vistas visibles, si falta `hashchange` o si las alertas no van antes que las métricas.
- **Panel orientado a la respuesta:** alertas primero (API caída, router caído, unidades en failed, lock/lease/slot,
  token ausente, fallos ajenos del host) con una tecla que salta a la vista que lo resuelve; contadores (modelos cargados,
  decode tok/s, slots ocupados, prefill tok/s) que muestran `IDLE`/`UP`/`DOWN` en lugar de inventar movimiento; medidores
  LED de RAM libre, VRAM (usada/total), carga y servicios del stack (las unidades en failed no listadas en `services`
  cuentan en el total); traza de decode (línea verde) y prefill (ámbar) con explicación cuando el router está idle.
- Router: LEDs activo/inactivo, estado del router y de la API por separado, presets por modelo (`[alias]` / `[model:alias]`).
- Guardas: circuito de reinicio fail-closed dibujado como tal (lock / lease / slot ocupado), botón de reinicio con
  confirmación y estados disabled según la API. Journal: selector de unidad acotado, contador de líneas y la unidad
  deshabilitada cuando no hay datos. Runbooks: índice + lectura en modal, con estado vacío honesto.
- i18n ES/EN completo para las siete vistas; `kbd` para atajos; toasts para resultados; modal con `role="dialog"`.
- Placeholders `-` (segmento g encendido) y sin em-dashes en datos; `h2` para el título del modal (orden de encabezados).
- Gate de diseño: detector Impeccable con 0 errores; 7 warnings revisados (leyendas mayúsculas de 11px, mayúsculas en
  leyendas, fuente de sistema) — decisión documentada en `DESIGN.md`.
- QA de navegador (Playwright, read-only, contra la instancia LAN): 48/48 checks, 0 errores de consola, ES/EN, móvil
  390px; auditoría de layout 21/21 combinaciones vista×viewport sin clipping, sin solapes, contraste ≥ 4.5:1.

## 0.2.1 — 2026-12-01

### QA desde la LAN
- `ops/bin/miniv-health-api.py`: `MINIV_HEALTH_BIND` (default sigue en `127.0.0.1`; el banner avisa si se bindea a una
  dirección no-loopback). La unidad systemd no cambia: exponer a la LAN es opt-in vía drop-in.
- `scripts/install-common.sh`: `--no-engine` instala solo el control-plane (SPA + Health API + unidades) sin exigir el
  binario del engine (implica `--no-build`) — para QA del Command Center o para apuntar a un router ya existente.
- README: acceso LAN opt-in (drop-in `bind.conf`, sin tocar el router) y receta de QA aislado (prefix/HOME/puertos
  temporales, `--no-engine --no-deps --no-start`, API read-only con el bus de usuario real).
- `/api/status` y `/health`: `failed` solo contiene unidades de este stack (`miniv-*`, `wiki-llm`, `local-librarian-mcp`);
  los fallos ajenos del host van en `other_failed` (el SPA los lista como "host: N failed") y ya no degradan el estado.
- `presets()`: acepta secciones de modelo con nombre plano (`[alias]`, como el template y los ini reales de llama-server) además de
  `[model:alias]`, y omite `[*]` (global) — antes el panel de presets salía vacío con un ini real.
- Tests: 43 (Health API 17 incl. bind, scope de failed y presets, SPA estático 6, detector 11, lanes 9).

## 0.2.0 — 2026-12-01

### Command Center (SPA) + Health API v2
- `ops/ui/miniv-stack-home.html`: Command Center público (v6) servido por la Health API en `127.0.0.1:8788/`: KPIs live del
  router, sparkline, modelos/presets, unidades systemd, guardas de reinicio, host + build instalado, journal acotado, runbooks.
  Sin CDN, ES/EN, `escapeHtml` en todo valor interpolado, `node --check` como test.
- `ops/bin/miniv-health-api.py` v2: `/` (SPA), `/health`, `/api/status`, `/api/docs` + `/docs/<name>` (sin path traversal),
  `/api/journal` (unidades acotadas), `/api/control` y `/api/smoke` **solo con opt-in + token** (`403` si no; `409` si una
  guarda bloquea). Reinicio del router fail-closed: lock, lease, slot ocupado, dos chequeos idle.
- `scripts/enable-control.sh`: crea/elimina únicamente el drop-in `miniv-health-api.service.d/control.conf`; rc=4 si no hay bus de usuario.

### Installer: detección de hardware → build recomendado
- `scripts/detect_hardware.py` (read-only, stdlib): CPU, GPU (sysfs/lspci/nvidia-smi), ICDs Vulkan, `nvcc`, macOS/Metal →
  recomendación `vulkan|cuda|metal|cpu` con razones, alternativas y warnings. `--backend auto` es el default de `install.sh`
  (confirmación `[Y/n]` solo con TTY; `--dry-run` intacto).
- Backend `cuda` en `engine/build.sh` e `install-common.sh` (`-DGGML_CUDA=ON`), paquetes por distro/backend, `build-cuda`.
- `install.ps1`: `-Backend auto|vulkan|cuda|cpu` con detección WMI.
- El installer copia el SPA al prefix, escribe `state/build-info.json` (backend, flags, commit, hardware detectado) y habilita
  `miniv-health-api.service`. `uninstall.sh` limpia su drop-in. `README.md` también en `<prefix>/docs/`.

### Hardening
- `uninstall.sh`/`install-common.sh`: un fallo de `systemctl --user` (sin bus) ya no aborta la operación a medias.
- `lanes/tests/miniv-router-guard-verify.sh` (verificación destructiva, se renderiza en el prefix): la copia del repo se niega a
  ejecutarse (rc=2) para que nadie la corra sin renderizar.
- Suites aisladas: `ops/tests/test_health_api.py` (14), `ops/tests/test_stack_home_static.py` (6, incluye `node --check`),
  `scripts/tests/test_detect_hardware.py` (11), `lanes/tests/test_miniv_lane_status.py` (9) — 40 tests.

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
