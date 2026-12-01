# Integración con Hermes Agent

* `miniv-model` — cambia el modelo por defecto de un perfil de [Hermes Agent](https://hermes-agent.nousresearch.com)
  para usar un alias del router (edita la config del perfil con backup). Úsalo solo con el router vivo y en idle.
* **Health checks mecánicos sin LLM.** Todo job de cron que sea un script (HTTP 200, proceso vivo, archivo presente)
  debe ser `no_agent: true` + `script`; stdout vacío = silent, exit ≠ 0 = alerta. Un job agéntico de este tipo costó
  ~1.028 tokens cada 5 min durante 20.761 ejecuciones y desalojaba el prompt cache de sesiones largas
  (`docs/mechanical-healthchecks.md`).

```bash
hermes -p <perfil> cron edit <job-id> --no-agent --script chromium-cdp-health.sh --prompt ""
hermes -p <perfil> cron runs <job-id>      # "Mode: no_agent (script)" · "Status: silent"
```

Clasifica cada job del perfil en *mecánico* (→ `no_agent`) o *deliberadamente LLM* (curaduría, resúmenes). En el host
de referencia ya eran `no_agent`: Wiki-LLM Health Check, Model Resilience Sentinel, Kanban Autopilot; el único
agéntico era el de CDP.
