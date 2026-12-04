# Receta: decodificación especulativa DSpark y cómo certificarla

Aplica a un modelo con un **drafter** DSpark publicado (por ejemplo una lane de chat de 26B con su drafter Q8_0 de ~0,5 GB)
en un build de llama.cpp que implemente `--spec-type draft-dspark`. El método sirve para cualquier decodificación
especulativa (draft-mtp, etc.): lo importante es **medir contra la receta actual** y no asumir nada.

## Flags

```
-md <drafter.gguf> --spec-type draft-dspark --spec-draft-n-max 2 -ngld 99
```

- `-md` carga el modelo de borrador; `-ngld 99` lo sube entero a GPU.
- `--spec-draft-n-max N` es la profundidad máxima del borrador. La documentación del autor dice probar **cualquier valor de
  1 a 6**; `--spec-draft-n-min` no está documentada (empirismo propio).

## Qué medir (en orden, cada cosa bajo custodia exclusiva de la GPU)

1. **Base vs draft con la misma batería.** Misma sesión por brazo, temperatura 0, semilla fija: una batería de casos
   funcionales (humo, tool-call, JSON, código con doctests…) + tokens/s de decode **ponderados** por tokens generados.
   Criterio: misma tasa de aprobación y ganancia ≥ 10 %.
2. **Aceptación del draft** desde el log del servidor: líneas
   `draft acceptance = X (A accepted / B generated)`; reporta aceptados y generados totales, no solo la tasa media.
3. **Barrido de profundidad** `--spec-draft-n-max` ∈ {1..6} con la misma sonda; una muestra por punto solo sirve para
   descartar, no para elegir: si dos valores están a < 5 %, repite antes de mover el valor.
4. **Aguja de contexto largo** (p. ej. ~124 k tokens con 5 agujas) para probar que el draft no rompe la recuperación al
   final del contexto. Si la receta razona (`--reasoning-budget N`), la sonda necesita `max_tokens > N + respuesta`.
5. **Canario de ciclo de vida de la unidad real** con la receta promovida: arranca la unidad (su preflight pineado debe
   pasar), exige el alias en `/v1/models`, confirma en el journal que el motor especulativo se cargó con la profundidad
   esperada, corre la batería en el puerto real, para la unidad y verifica que la custodia quedó libre y el router volvió.

## Números de referencia (26B UD-Q4_K_XL, Vulkan, 48 GiB de VRAM)

| métrica | sin draft | DSpark n = 2 |
|---|---|---|
| batería de 13 casos | 13/13 · 29,5 tok/s | 13/13 · 37,3 tok/s (+26,5 %) |
| generación de código | 30,2 tok/s | 43,3 tok/s (+43 %) |
| aceptación del draft | — | 0,73 |
| profundidad 1–6 (tok/s) | — | 37,7 / 44,5 / 45,9 / 46,3 / 43,3 / 45,2 |
| aguja 122 k tokens | — | 5/5; prefill 73 tok/s; decode 21,7 tok/s al final |

Batería en la unidad real tras la promoción: 13/13 a 37,5 tok/s; arranque en frío de la lane ≈77 s.

## Promoción gobernada

1. `preflight`: evidencia en verde (batería, ganancia, aguja) + SHA-256 de los archivos nuevos + backups fechados del
   registro y del preflight pineado.
2. `apply`: flags de la receta + entrada en el `change_log` con la autoridad + el preflight exact-match enmendado (drafter
   pineado por bytes y hash; variante permitida nueva; cualquier otra disposición sigue fallando).
3. `verify`: releer todo, incluido «las demás lanes son idénticas al backup»; imprimir el comando de rollback.
4. Canario de ciclo de vida (paso 5 de arriba). Si falla: rollback automático a los backups.
5. `finalize`: estatus de certificado solo con el recibo del canario.

Reglas del canario de ciclo de vida: no tomes la custodia por fuera (la unidad la toma y la suelta sola), no exijas una GPU
vacía (el modelo residente del router es el estado de reposo), restaura la puerta de modelos si es `PartOf` del router, y
espera con acotación la salud del router tras la parada.
