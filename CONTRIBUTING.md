# Contributing

1. **Evidencia primero.** Cambios de presets/recetas vienen con números medidos (`llama-bench`, recibo de sesión,
   journal) y el host donde se midió. Sin cifras inventadas ni "debería".
2. **Parches del motor como serie.** Un commit por comportamiento sobre el commit fijado (`engine/patches/`,
   `git format-patch`); actualiza `engine/README.md`. Nunca un fork squasheado.
3. **Mecánico = sin LLM.** Checks, snapshots y smokes son scripts; nada de health checks con turnos de modelo.
4. **Rutas como tokens.** En configs/scripts usa `__MINIV_STACK_HOME__`, `__MINIV_MODELS_DIR__`, `__HOME__`,
   `__MINIV_BUILD_DIR__`; el installer las renderiza.
5. **Gate anti-fugas.** `python3 scripts/verify-sanitized.py` debe pasar antes de publicar: sin rutas privadas,
   hosts, IPs, tokens ni nombres internos.
6. **Fail-closed.** Reinicios del router solo en idle y sin lock/lease; cada benchmark escribe su propio resumen.
7. PRs: descripción del síntoma → causa raíz → fix → cómo se verificó. Idiomas: español o inglés.
