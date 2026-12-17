# Receta: lanes de baja VRAM con pesos alternativos (Fast, max-context y combinado)

Aplica cuando un peso alternativo de la misma familia de arquitectura (por ejemplo un fine-tune o una cuantización
experimental de un 35B-A3B) pasa la batería de formato y se quiere servir **sin reemplazar al lane certificado**: tres
lanes por peso sobre el runtime certificado y la plantilla de custodia de la clase, registrados como
`STAGED_NOT_CERTIFIED` con un *shim* sobre el registrador sellado. El ejemplo real (MiniV, 2026-12-16): dos pesos de
Qwen4-35B-A3B — `GSQ-RCO IQ3_XXS` (ukisai) y `Uncensored v2 Q5_K_M` (Jackrong) — con los lanes `gsq-fast/-ctx/-max` y
`unc-fast/-ctx/-max`.

## Las tres variantes

| variante | ctx servidor | cap Pi | batch / ubatch | para qué |
|---|---|---|---|---|
| **fast** | 131072 | 114688 | 4096 / 1024 | agente con poca VRAM libre; es la receta medida en la ventana de cola |
| **ctx** (max-context) | 262144 | 196608 | 2048 / 512 | contexto largo con el micro-batch conservador de la familia |
| **max** (combinado) | 262144 | 196608 | 4096 / 1024 | contexto máximo con la receta de batch del Fast |

Puertos consecutivos libres (en el ejemplo 9252–9257), un *provider* propio por lane, un atajo de wrapper por lane
(`pi-dev gsq-fast`, `pi-dev unc-ctx`, …).

## Flags (comunes a las tres; sólo cambian `-c`, `-b`, `-ub`, `--alias`)

```
--cache-ram 0 -ngl 999 --fit off -fa on --jinja --load-mode mmap --lazy-mode on
-ot per_layer_token_embd=CPU --spec-type none -t 7 -b <batch> -ub <ubatch> -c <ctx>
--alias <lane> --metrics --slots --mmproj <mmproj del peso>
--reasoning on --reasoning-budget 4096 --reasoning-budget-message "…"
--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0
```

- `--spec-type none`: estos pesos no traen una cabeza MTP compatible; un draft del modelo base no se asume.
- `-ot per_layer_token_embd=CPU` + `--lazy-mode on`: la tabla Engram (en GSQ, 38 GiB en un segundo shard) queda en el
  host por mmap perezoso; el cgroup del lane puede llegar a su techo por **caché de archivo** (reclaimable) sin que la
  memoria anónima pase de ~0,6 GiB.
- KV f16, `--cache-ram 0`, `MemoryMax=11G`, `MemorySwapMax=0`, `RuntimeMaxSec=infinity`: la envoltura de la familia.

## Cómo se registra (sin tocar el registrador certificado)

1. **Shim con anclas contadas sobre el motor intacto.** El motor (`register-qwen4.py` + su shim de variantes) se
   importa comprobando SHA-256 antes y después; el shim de la familia reasigna **en memoria** quant, pins de pesos,
   runtime, la descripción del drop-in y la línea del registro, y rechaza si cualquier ancla no aparece exactamente una
   vez. El fuente original de `mode_apply` se captura **antes** de `configure()` (después el motor lo recompila y
   `inspect.getsource` ya no resuelve sus líneas).
2. **Ensayo sobre copias inertes en el host real**: `plan → apply → verify → wire → verify` para las seis lanes,
   comparación por nombre de toda lane/*provider*/entrada previa, compilación del selector con el compilador de
   TypeScript real, `bash -n` del wrapper, rollback en orden inverso hasta superficies byte-idénticas, y controles
   negativos (motor manipulado, tabla alterada, pins hacia rutas vivas, rollback fuera de orden).
3. **`plan` vivo** por lane (sólo lectura), luego **`apply`** con `live_idle` (alias protegido cargado, slots inactivos,
   sin leases ni sentinel): la lane queda `STAGED_NOT_CERTIFIED`, unidad `inactive`/`disabled`, con recibo y backups.
4. **Ciclo de vida por el mecanismo real** (abajo). Sólo con su recibo en verde se ejecuta **`wire`** (provider,
   selector, wrapper, catálogo con los números medidos). `finalize` (CERTIFIED) exige además batería 13/13, aguja ≥ cap
   de Pi, visión, spec-wins t1/t2, STAR FORGE con QA técnico/manifest, lifecycle y restore propios y recetas on/off medidas (waiver explícito limitado a la gate autorizada cuando corresponda): **no** lo da el mero registro o cableado.

## Ciclo de vida de la lane real (lo que se exige antes del cableado)

1. `systemctl --user start miniv-flash-next@<lane>` — el drop-in de la instancia ejecuta su preflight pineado (SHA-256
   de todos los shards), toma custodia (router, watchdog y timers se detienen) y arranca el servidor en su puerto.
2. `/props` → `n_ctx` servido **igual** al declarado; humo `LANE_OK` con el razonamiento del lane.
3. Batería de formato (código / prosa / JSON × 2, `temperature 0`) + sandbox `docker --network=none` + JSON
   byte-idéntico; un turno de agente con razonamiento encendido (respuesta exacta y `stop`).
4. En `ctx`/`max`: tres agujas a ~146 k tokens de prompt (por encima del contexto del Fast); en `fast`: no aplica.
5. `systemctl --user stop`: custodia liberada, router activo, alias protegido único cargado, `RESTORE_OK` exacto,
   timers activos, sin sentinel ni estado de custodia, dos procesos `llama-server` (router + hijo).

## Números de referencia (MiniV, Radeon 8050S 64 GiB, runtime mainline b13018, 2026-12-16)

Ver la tabla de la entrega (`docs/lessons-2026-12-16.md` y el recibo de la campaña en el repositorio privado): decode
por lane en batería, prefill, tiempo de arranque real (SHA + custodia + carga ≈ 170–200 s), memoria anónima del lane
(≤ 0,6 GiB en el ciclo inicial), host libre (≥ 10,2 GiB según lane) y aguja inicial 3/3 a 145 854 tokens en las cuatro lanes amplias. El ciclo técnico posterior sí recuperó 3/3 a **123249 tokens en Fast** y **210381 en ctx/max**, por encima de sus caps Pi; las seis pasaron batería 13/13 y visión básica. Eso aún no acredita su certificación integral.

La VRAM histórica quedó corregida por fase: GSQ Fast sirviendo midió **19,145306–19,153214 GiB globales**; el **27,251217 GiB** apareció tras solicitar su parada, durante la recarga del default. R4 aislado tuvo máximo **20572041216 bytes = 19,159206 GiB**; la etiqueta vieja «20,6 GiB» confundía GiB con GB decimal. No atribuir el total de una transición a la lane ni inferir un reparto histórico por PID sin su snapshot. El colector corregido deduplica clientes DRM por driver/dispositivo/cliente, conserva raw/identidades y no trata memoria compartida como partición física exclusiva.

## Cierre de certificación sin falsos verdes

- Mantén dos identidades OFF cuando el alias esté en el prefijo del comando medido: lista/digest canónicos para el validador sellado y lista/digest medidos para comando/waiver, con alias/modelo servido comprobados aparte. No alteres el motor para hacer coincidir un recibo.
- Un waiver sólo cubre el fallo autorizado: autoridad, lane, receta, flags, caso/conteos y hashes primarios deben coincidir; restore, fase de proceso, alias y modelo siguen siendo obligatorios. Releer un waiver idéntico no debe reescribirlo.
- Acumula los resultados por lane; un `--only` exitoso no declara la familia completa. Cualquier exit de builder/finalizer/SSH no cero se propaga aunque el payload diga `CERTIFIED`; el agregado requiere exactamente las seis lanes.
- Ejercita las formas de datos reales del shim: el variant crudo puede llevar la clave de pesos como string y la sesión el objeto resuelto. Los mocks no deben ocultar ese límite. QA de artefacto requiere campos observados y tipados y copias best/QA coherentes, no ausencia de errores como sustituto de pruebas.

## Resultado de la campaña · 2026-12-17

Evaluación cerrada: **dos CERTIFIED y cuatro FAIL documentados**, no seis certificaciones. `gsq-max` y `unc-ctx` completaron el finalize sellado (13/13, visión básica, aguja 3/3 a 210381 tokens, t1 7/7, t2 8/8, STAR FORGE con QA técnica). Las demás siguen STAGED: tres agotaron t2; GSQ Context cerró con siete rondas calificadas (mejor 7/8) y una ronda final sin calificación oculta retenida. No se renovaron intentos.

OFF conserva 12/13 y su waiver acotado, sin selección. Los STAR FORGE de GSQ Max y Uncensored Context tienen QA humana aprobada por Jeisson Rojas (2026-12-17), con publicación y fusión autorizadas; los estados de las otras lanes no cambian. [Matriz de resultados y límites](../docs/lessons-2026-12-17.md). Los esquemas nativos/integrales conservan su versión literal aceptada; no se rebautizan como v2. Certificación, registro, actividad y aprobación humana son estados distintos.

## Rollback

Por lane y en orden inverso al cableado: restaura las cuatro superficies desde los backups del último `wire`, quita la
entrada del registro (sólo si sigue `STAGED_NOT_CERTIFIED`) y borra exactamente los archivos propios del recibo; un
archivo ajeno en el directorio de receta o del drop-in es un rechazo, nunca un `rmtree`.
