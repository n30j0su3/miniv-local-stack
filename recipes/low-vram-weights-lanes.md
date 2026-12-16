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
   de Pi, visión y QA de artefacto: **no** lo da esta receta.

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
(≤ 0,6 GiB), host libre (≥ 10,9 GiB) y aguja 3/3 a 145 854 tokens en las cuatro lanes de contexto amplio. Reporta la
VRAM con la medida del método que cites: el runner aislado y la unidad real no dan la misma cifra para el mismo peso,
y esa diferencia queda como abierta.

## Rollback

Por lane y en orden inverso al cableado: restaura las cuatro superficies desde los backups del último `wire`, quita la
entrada del registro (sólo si sigue `STAGED_NOT_CERTIFIED`) y borra exactamente los archivos propios del recibo; un
archivo ajeno en el directorio de receta o del drop-in es un rechazo, nunca un `rmtree`.
