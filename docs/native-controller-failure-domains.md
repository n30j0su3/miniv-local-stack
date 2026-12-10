# Lecciones de controlador: cuando el fallo es del arnés, no del modelo

## Resumen

Dos ejecuciones nativas terminaron en FAIL del controlador. Ninguna completó una tarea nativa aceptada; la primera dejó borradores sustantivos. Los abortos ocurrieron en el controlador, después de un rechazo correcto de ruta y de una lectura de archivo todavía inexistente. Eso no permite concluir ni incapacidad ni calidad aprobada del modelo. Este documento separa esos dominios y fija reglas para que un controlador no confunda un fallo de infraestructura con una señal sobre el modelo.

## Qué ocurrió

- **Intento uno.** Una ruta de recibo venía mal tipeada. El guard de workspace la rechazó. Ese rechazo es el comportamiento correcto: el guard debe fallar cerrado ante rutas no declaradas.
- **Recuperación del lease.** Al intentar mover el estado de coordinación entre dos sistemas de archivos distintos, el sistema operativo rechazó la operación de renombrado por cruzar dispositivos (error de enlace entre dispositivos, EXDEV). El estado quedó restaurado por el proceso padre.
- **Intento dos.** El agente leyó un archivo de progreso del propio protocolo antes de que ese archivo existiera. El controlador convirtió la ausencia en fatal.
- **Recursos.** Los resultados no muestran OOM ni cortes de monitor. No hay evidencia para atribuir estos fallos a presión de memoria o a un watchdog.

## Lecciones

### 1. Un guard que falla cerrado es una función, no un bug

Un guard de workspace que rechaza rutas no declaradas está haciendo su trabajo. La ruta mal tipeada era un error del llamador, no una licencia para relajar la política. Regla: nunca "arreglar" un guard aflojándolo después de un rechazo correcto; permitir únicamente la corrección local acotada ya declarada, seguida de escritura y lectura exitosas. No reabrir sesiones automáticamente después del límite anunciado.

### 2. "Todavía no existe" no es lo mismo que "falta"

Un archivo que el protocolo crea más adelante es, por definición, ausente al inicio. Tratar su ausencia como fatal convierte un estado de espera normal en un fallo. Regla: distinguir tres casos antes de decidir — ausencia esperada (crear o corregir dentro de un presupuesto acotado), ausencia inesperada (adjudicar) y ausencia por error de ruta (corregir dentro del workspace permitido). El controlador debe codificar esa distinción, no delegarla al juicio del agente en caliente.

### 3. El estado de coordinación no cruza fronteras de sistema de archivos a ciegas

Un renombrado atómico solo es atómico dentro del mismo sistema de archivos. Cruzar un punto de montaje puede fallar con EXDEV incluso cuando origen y destino parecen rutas vecinas. Regla: el estado de coordinación (leases, marcadores, recibos temporales) vive en el mismo sistema de archivos que su punto de consumo; si hay que cruzarlo, usar copia, verificación de integridad y publicación por renombrado dentro del destino, nunca un move directo entre dispositivos. Y todo intento de restauración debe ser verificable: el padre comprueba el estado restaurado antes de declarar recuperación.

### 4. El aborto del arnés no adjudica la calidad de la tarea completa

Un aborto del controlador tras un error local no basta para adjudicar la calidad de la tarea completa ni para diagnosticar un crash del servidor. El error observado del agente —por ejemplo, una ruta incorrecta— se conserva como tal; tampoco se convierte la falta de un resultado completo en una absolución del modelo. Regla: cada FAIL debe describir el error original, el dominio del aborto y el alcance que realmente puede evaluarse. Si no se completó el contrato, el resultado de calidad de la tarea sigue sin adjudicar.

### 5. Los estados de lane deben ser honestos y explícitos

Una lane puede conservar la aceptación y certificación de su dueño, mientras otras siguen en estado staged sin promoción. Mezclar esos estados en un informe hace que un lector asuma trabajo real donde solo hubo preparación. Regla: publicar el estado exacto de cada lane (certificada, aceptada, staged) y no inferir calidad desde un estado intermedio. Estar staged indica que quedan gates pendientes o no aprobados; no significa que nunca se haya ejecutado una evaluación.

### 6. Recuperar no es solo matar procesos

Matar el cliente y liberar la lane puede dejar el estado a medias. La recuperación completa incluye: terminar lo propio, confirmar que la lane quedó inactiva, restaurar el estado base y verificar que la restauración ocurrió. Regla: una recuperación sin verificación es una suposición, y una suposición no se reporta como recuperación.

## Checklist para controladores nativos

- [ ] El guard de rutas falla cerrado y el llamador corrige la ruta, no la política.
- [ ] Cada FAIL queda etiquetado por dominio antes de cualquier conclusión.
- [ ] La ausencia esperada de un artefacto tiene un camino de espera, no un fatal.
- [ ] El estado de coordinación no cruza sistemas de archivos con un move directo.
- [ ] La restauración se verifica contra el estado base antes de declararla.
- [ ] Los recursos (memoria, watchdog) se declaran solo con evidencia en los resultados.
- [ ] Los estados de lane (certificada, aceptada, staged) se reportan por separado.

## Lo que este documento no afirma

- No afirma nada sobre la calidad, capacidad o rendimiento de los modelos o lanes involucrados.
- No afirma que se completara trabajo real en ninguno de los intentos.
- No atribuye los fallos a memoria, hardware o supervisión: no hay evidencia de ello en los resultados.
- No reproduce rutas, identificadores, credenciales ni contenido operativo de ningún entorno.
