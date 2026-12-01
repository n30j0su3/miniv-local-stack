# MiniV llama.cpp router para Pi

Endpoint default: `http://127.0.0.1:9161`

Este servicio reemplaza el single-lane fijo en 9161 por un router llama.cpp compatible con `pi-llama-cpp`. El router lista todos los modelos registrados y Pi puede cargarlos/cambiarlos desde `/models`.

- Presets: `__MINIV_STACK_HOME__/router/miniv-router-models.ini`
- Servicio: `systemctl --user status miniv-router.service`
- Smoke: `__MINIV_STACK_HOME__/router/miniv-router-smoke`
- Regla de memoria: `--models-max 1` para cargar un modelo grande a la vez.

