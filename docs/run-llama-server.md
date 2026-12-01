# Correr llama-server: el binario compilado y sus flags

Este es el runbook de "cómo se levanta el motor". Hay dos formas de correr `llama-server` con este stack y
las dos usan **el mismo binario compilado**; la diferencia es si los flags del modelo vienen de un INI de presets
(el router) o de la línea de comandos (una prueba puntual).

## 1. Dónde está el binario

| Qué | Ruta (bajo `__MINIV_STACK_HOME__`) |
|---|---|
| Launcher (úselo siempre) | `bin/llama-server-miniv` |
| Binario compilado | `engine/src/build-<backend>/bin/llama-server` (+ `libggml*.so` en la misma carpeta) |
| Backend y build instalados | `state/build-info.json` (`backend`, `build_dir`, `engine_version`) — también en el Command Center → Host |

El launcher solo hace dos cosas: pone `LD_LIBRARY_PATH=<engine>/build-<backend>/bin` y ejecuta el binario con los
argumentos que usted le pase. Si copia el binario a otra parte, copie las `.so` con él o no arrancará.

```bash
__MINIV_STACK_HOME__/bin/llama-server-miniv --version     # debe imprimir la versión del engine
```

## 2. Forma A — con presets (la del router, en producción)

Un solo proceso, un INI con un `[alias]` por modelo, y los flags **de cada modelo dentro del INI**. La línea de
comandos solo lleva flags del proceso (puerto, cuántos modelos residentes, caché, observabilidad):

```bash
__MINIV_STACK_HOME__/bin/llama-server-miniv \
  --host 127.0.0.1 --port 9161 \
  --models-preset __MINIV_STACK_HOME__/router/miniv-router-models.ini \
  --models-max 1 --parallel 1 --cache-ram 4096 --decision-seqs 12 \
  --props --metrics --slots
```

Esa es exactamente la orden que corre `miniv-router.service` (el unit base trae `--cache-ram 2048`; el drop-in
`zz-cache-ram.conf` lo sube a 4096 y añade `--decision-seqs 12`). El Command Center se la muestra tal cual en
**Runbooks → Receta activa**, leída de systemd, para que nunca tenga que adivinar qué flags están vigentes.

Flags del proceso que conviene conocer:

| Flag | Qué hace |
|---|---|
| `--models-preset <ini>` | carga los alias del INI; `load-on-startup = true` decide cuál reside al arrancar |
| `--models-max N` | cuántos modelos pueden estar residentes a la vez (1 en el host de referencia) |
| `--parallel N` | slots concurrentes por instancia |
| `--cache-ram MB` | RAM para el prompt cache compartido (la evicción a 105K tokens con 2048 se resolvió con 4096) |
| `--props --metrics --slots` | los endpoints que lee el Command Center (`/props`, `/metrics?model=`, `/slots?model=`) |
| `--tools get_datetime` | tool de fecha/hora expuesta a los agentes (opcional) |
| `--path <dir>` | UI estática propia (opcional) |

Para **añadir o cambiar un modelo** no se toca esta orden: se edita el INI (`router/miniv-router-models.ini`),
se copian los flags de la receta más parecida (`recipes/`) y se reinicia el router **en idle** (ver
`operations.md` → "Reiniciar el router sin matar sesiones").

## 3. Forma B — un modelo con flags en la línea de comandos (pruebas)

Para probar un modelo o unos flags sin tocar el INI. Las claves del INI son los mismos nombres de opción largos
de `llama-server`: las que llevan valor van como `--clave valor` (`ctx-size = 131072` ↔ `--ctx-size 131072`) y las
booleanas como switch (`no-mmap = true` ↔ `--no-mmap`, `jinja = true` ↔ `--jinja`). Una receta se traduce 1:1:

```bash
__MINIV_STACK_HOME__/bin/llama-server-miniv \
  -m /mnt/models/35b-moe/<modelo>-Q6_K.gguf \
  --host 127.0.0.1 --port 9177 \
  --ctx-size 131072 --batch-size 2048 --ubatch-size 1024 --threads 7 \
  --n-gpu-layers 99 --cache-type-k turbo4 --cache-type-v turbo3 --cache-reuse 256 \
  --no-mmap --flash-attn on --jinja \
  --props --metrics --slots
```

Use un **puerto distinto** (9177 aquí) para no chocar con el router. `Ctrl+C` lo detiene. Si el modelo es
multimodal, añada `--mmproj <mmproj>-F32.gguf`. Los valores de `recipes/<receta>.md` son los que se midieron en el
host de referencia: en otra máquina cambian los números, no las proporciones.

## 4. Flags por backend

| Backend (`install.sh --backend`) | Qué cambia en la orden | Entorno |
|---|---|---|
| `vulkan` (Linux, AMD/Intel/NVIDIA) | nada: el binario ya está compilado para Vulkan | el unit exporta `GGML_VK_DISABLE_COOPMAT=0` y `RADV_PERFTEST=aco,gpl` (RADV) |
| `cuda` (NVIDIA) | nada: compilado con `-DGGML_CUDA=ON`; `--n-gpu-layers 99` | cableado en el installer, **no medido** en hardware NVIDIA |
| `metal` (Apple silicon) | nada: compilado con Metal; `--n-gpu-layers 99` | experimental |
| `cpu` | `--n-gpu-layers 0` en el INI (o `-ngl 0`); espere menos tok/s | verificado end-to-end en CI local |

No hay que pasar `--device` ni elegir la GPU en el host de referencia (una sola iGPU). Con varias GPUs, añada
`--device <id>` consultando el listado que imprime el binario al arrancar.

## 5. Saber que arrancó bien

```bash
curl -s 127.0.0.1:9161/health          # responde ANTES de que el modelo esté cargado
curl -s 127.0.0.1:9161/v1/models | jq '.data[].status.value'   # espere "loaded" (60–90 s en el host de referencia)
__MINIV_STACK_HOME__/bin/miniv-router-smoke   # /health, /props, /v1/models por alias
journalctl --user -u miniv-router.service -n 50 --no-pager   # línea "server is listening" / errores de Vulkan
```

Síntomas típicos: `EngineDied` al arrancar o pérdida de sesiones ante una request corta = motor sin los parches
del stack (reinstale sin `--no-build`); `llama-server: error while loading shared libraries` = binario movido sin
sus `.so` (use el launcher); `VK_ERROR_INCOMPATIBLE_DRIVER` = driver Vulkan ausente o demasiado viejo.
