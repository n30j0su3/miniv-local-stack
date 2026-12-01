# Local Librarian MCP (opcional)

`local-librarian-mcp` es un **launcher** de una fachada MCP (*Model Context Protocol*) de **solo lectura** sobre un
índice local de documentos ("Local Librarian"): permite a un agente buscar y leer documentos locales sin que el
índice viva en el contexto del modelo. Se instala con `install.sh --librarian`.

## Qué instala
* `__MINIV_STACK_HOME__/bin/local-librarian-mcp` (y symlink en `~/.local/bin/`): wrapper de bash que localiza el
  plugin bajo `$HERMES_HOME/plugins/local_librarian` y su venv (`plugins/local_librarian/.venv-mcp`), exporta
  `PYTHONPATH` y ejecuta `python -m local_librarian.mcp_server --hermes-home $HERMES_HOME "$@"`.
* `local-librarian-mcp.service` (systemd --user): transporte `streamable-http` en `127.0.0.1:8787` con token-file.

## Requisito
Necesita el **plugin `local_librarian`** (paquete Python propio con su venv `.venv-mcp`) bajo
`${HERMES_HOME:-$HOME/.hermes}/plugins/local_librarian`. **Este repositorio no distribuye el plugin**: si no está
presente, el installer deja el launcher instalado pero **inactivo** y lo avisa.

## Configurar un cliente MCP
```json
{ "mcpServers": { "local-librarian": { "command": "__HOME__/.local/bin/local-librarian-mcp", "args": [] } } }
```
Con el servicio activo también puedes apuntar al transporte HTTP (`127.0.0.1:8787`, token del archivo
`~/.hermes/local_librarian/mcp.token`; la ruta exacta del endpoint la muestra `--help` del server del plugin).

## Superficie
Solo lectura (búsqueda, lectura de documentos, propuestas guardadas en `~/.hermes/local_librarian/proposals.jsonl`).
No ejecuta código ni escribe en el índice: las propuestas de cambio quedan registradas para revisión humana.
