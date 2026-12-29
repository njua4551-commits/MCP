## MCP por sesión local · OpenCode 2.6.7

Excepción opcional: `$XDG_STATE_HOME/opencode/public-playwright.json` contiene una lista JSON de directorios absolutos. Solo en ellos los hijos directos pueden usar `obscura_leer` y `browser_*` mientras su sesión principal tenga Playwright seleccionado. No se copian selecciones ni se sustituye el ID. Requiere el broker con `PLAYWRIGHT_SESSION_FILE` restringido a sesiones principales para impedir Firefox. Las reglas de denegación y confirmación siguen vigentes. Apagar Playwright en el padre revoca las siguientes llamadas heredadas.

Requiere un panel de selección que llame a `remember(id, directory, names)` antes de conectar y que desconecte solo si `wanted(directory, name)` es falso. El menú nativo y la API de transporte por sí solos no conceden acceso. La selección local se guarda en `$XDG_STATE_HOME/opencode/mcp-selection` (por defecto `~/.local/state/opencode/mcp-selection`). Los chats nuevos y los subagentes empiezan sin selección. `percepcion` conserva su configuración global.

El servidor restaura al cargar la carpeta. La terminal vuelve a solicitar las ubicaciones guardadas al abrir, navegar y recibir foco. Cambiar de sesión o cerrar la terminal no ordena desconexiones. El catálogo es compartido: los nombres y las instrucciones pueden aparecer en otros chats. El hook de permisos deniega llamadas de herramientas y recursos sin selección, sin sustituir las restricciones de cada MCP. No es un aislamiento de procesos, del acceso al disco ni de clientes externos de la API.

Ejecutar `node --test selection.test.mjs`. Tras actualizar el complemento, recargar tanto servidor como terminal. Comprobar con dos sesiones y un MCP de prueba: encender en A, cambiar a B, verificar denegación en B, volver a A, reiniciar y apagar desde A.
