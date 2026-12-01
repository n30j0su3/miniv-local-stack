# Operación

Todo se instala bajo `__MINIV_STACK_HOME__` (por defecto `~/.local/share/miniv-stack`); el installer ya reemplazó
ese token por la ruta real en tu copia instalada.

## Router

```bash
systemctl --user status miniv-router.service
journalctl --user -u miniv-router.service -f
journalctl --user -u miniv-router.service --since "10 min ago" | grep -E "prompt eval|eval time|cache|evict"
miniv-router-smoke                       # /health, /props, /v1/models por alias (status.value)
curl -s 127.0.0.1:9161/slots | jq       # slots, prompts en vuelo
```

### Cambiar o añadir un modelo
1. Edita `router/miniv-router-models.ini`: nueva `[alias]` con `model = <ruta .gguf>` (y `mmproj` si es multimodal).
2. Copia los flags de la receta más parecida (`recipes/`); `ctx-size` según memoria.
3. `systemctl --user restart miniv-router` **solo en idle** (ver abajo).

### Reiniciar el router sin matar sesiones (fail-closed)
```bash
# 1) no actuar con lock/lease/slot ocupado
ls ~/.cache/miniv-router-maintenance.lock /run/user/$UID/pi-dev-selector-lease 2>/dev/null && echo "BUSY: no reiniciar"
curl -s 127.0.0.1:9161/slots | grep -q '"is_processing": true' && echo "tráfico activo"
# 2) dos chequeos idle consecutivos (≥30 s entre ambos)
# 3) systemctl --user restart miniv-router && sleep 3 && curl -s 127.0.0.1:9161/health
# 4) /health responde ANTES de que el modelo esté cargado: esperar status.value == loaded en /v1/models (60–90 s)
```

### Ajustar flags de producción
El unit base (`ops/systemd/miniv-router.service`) trae `--cache-ram 2048`; el drop-in
`miniv-router.service.d/zz-cache-ram.conf` lo reemplaza con `--cache-ram 4096 --decision-seqs 12` (se aplica al
final por orden alfabético). Para cambiar un flag: edita **el drop-in** (repite todos los flags), `daemon-reload`,
reinicia en idle. El INI **no** controla `--cache-ram` (un cambio ahí no tiene efecto: una sola fuente de verdad).

### Correr llama-server a mano (recetas)
El runbook con el binario compilado, el launcher y los flags está en [`run-llama-server.md`](run-llama-server.md):
forma A con presets INI (la del router), forma B con un modelo y flags en la línea de comandos. El Command Center
muestra en **Runbooks & recetas → Receta activa** la orden exacta que corre `miniv-router.service` ahora, leída de
systemd, para que no tengas que adivinar qué flags están vigentes.

## Lanes (si instalaste con `--lanes`)

```bash
miniv-start-lane                      # lista lanes y puertos desde lanes/config/miniv-lanes.json
systemctl --user start miniv-lane@<lane>   # preflight → custody acquire (router stop) → lane
systemctl --user stop  miniv-lane@<lane>   # custody release → router restaurado
miniv-flash-custody status            # quién tiene la GPU
journalctl --user -u "miniv-flash-next@<lane>" -f
```

* Cada lane tiene su drop-in `lanes/systemd/miniv-flash-next@<lane>.service.d/10-<lane>.conf` con
  `MemoryMax`, `TasksMax`, `RuntimeMaxUSec=4h` (el default de 100 min cortó sesiones largas).
* Cold start de una lane ≈ 60–75 s (preflight + carga); los clientes deben tolerarlo.
* La lane usa `ld`/`LD_LIBRARY_PATH` del build del motor (`engine/src/build-vulkan/bin`).

### Lock huérfano tras un reboot
Síntoma: watchdog en `maintenance`, `miniv-router-maintenance.lock` apunta a un archivo de custodia que ya no existe.
```bash
miniv-flash-custody recover-orphan     # escribe recibo (boot_id + backup) y elimina el lock
```
Nunca borres el lock a mano: el recibo es la evidencia de que fue una recuperación, no un descuido.

## Gestionar servicios desde el Command Center (opt-in)
Por defecto la Health API es read-only y el panel muestra las acciones deshabilitadas. Con control ON
(`scripts/enable-control.sh` + token `X-Miniv-Token`, ver README) la vista **Servicios & lanes** lista todas las
unidades systemd --user del stack (servicios, timers, watchdogs, lanes, las `failed`) y permite, por fila:

| Acción | Target | Qué hace |
|---|---|---|
| Iniciar / Parar / Reiniciar | `service:<unit>` (servicios y timers del stack; las plantillas `@` no) | `systemctl --user start|stop|restart` |
| Limpiar failed | `service:<unit>` | `systemctl --user reset-failed` |
| Iniciar / Parar / Reiniciar | `lane:<name>` | lanes instalados con `--lanes` |
| Reiniciar (guardado) | router | el único camino para el router: fail-closed (lock, lease, slot, dos chequeos idle) |

Reglas: la API nunca se reinicia a sí misma desde una petición, el router solo se reinicia por su camino guardado,
y un timer parado no vuelve a dispararse hasta que lo inicies. Cada acción pide confirmación en el panel y deja
la respuesta de la API (o el `409` con el motivo) en pantalla.

## Model Operator

| Tarea | Comando |
|---|---|
| Ver qué corre | `systemctl --user list-timers 'miniv-*'` |
| Health API | `curl -s 127.0.0.1:8788/health` |
| Watchdog | `journalctl --user -u miniv-router-watchdog.service --since today`; eventos en `state/evidence/miniv-router-watchdog/events.jsonl` |
| Uso | `state/metrics/` (snapshot cada hora); scorecard en `state/opportunities/` |
| Transición en curso | `~/.cache/miniv-router-transition.json` (gracia de 420 s durante cambios de modelo) |

## Backups y evidencia
* Unidades reemplazadas por el installer quedan como `<unit>.bak-<timestamp>`; presets como `miniv-router-models.ini.bak-<ts>`.
* Toda métrica publicada debe salir de un recibo/JSONL, no de memoria: `cmp_summary`, `events.jsonl`, snapshots.

## Actualizar
```bash
cd <repo>/miniv-local-stack && git pull && bash install.sh        # reutiliza el clone del motor; no repite parches
```
Cambiar `FORK_REF` en `scripts/install-common.sh` implica rebasar la serie (`engine/patches/`) y volver a medir.
