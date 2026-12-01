# Wiki-LLM (opcional)

Un **sitio MkDocs** (Material) que sirve tu conocimiento en Markdown en `http://127.0.0.1:9120`, pensado para que
los agentes lo consulten por HTTP (búsqueda full-text incluida) sin gastar tokens en contexto. Se instala con
`install.sh --wiki-llm`.

## Qué instala
```
__MINIV_STACK_HOME__/optional/wiki-llm/
├── wiki/                 ← tu wiki (Markdown bajo docs/, mkdocs.yml, site/ generado)
│   ├── .venv/            ← mkdocs + mkdocs-material (el unit espera wiki/.venv/bin/mkdocs)
│   ├── mkdocs.yml
│   └── docs/index.md
├── wiki-llm.service      ← systemd --user: mkdocs serve --dev-addr=127.0.0.1:9120 --no-livereload
└── requirements.txt
```

## Uso
```bash
systemctl --user status wiki-llm.service
# añadir páginas: __MINIV_STACK_HOME__/optional/wiki-llm/wiki/docs/**/*.md (+ nav en mkdocs.yml)
# la página servida va con retraso respecto al archivo: esperar la build (~20-30 s) antes de verificar
# build estricto antes de publicar:
cd __MINIV_STACK_HOME__/optional/wiki-llm/wiki && .venv/bin/mkdocs build --strict -q && echo ok
```

## Reglas aprendidas
* Bind por defecto `127.0.0.1`; para exponerlo en LAN usa un proxy con autenticación, no `0.0.0.0` a secas.
* `mkdocs build --strict` (rc=0) antes de reiniciar el servicio; después de editar, verificar la página servida,
  no el archivo.
* Un health check del wiki debe ser mecánico (`curl -fsS 127.0.0.1:9120/`), nunca un turno de LLM.
* El índice de búsqueda (QMD u otro) se refresca **a mano**; no lo lances desde el servidor en cada build.
