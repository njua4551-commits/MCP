# playwright-mcp

Este MCP **no es código propio**: es el paquete oficial de Playwright
([`@playwright/mcp`](https://github.com/microsoft/playwright-mcp)), instalado
globalmente con npm. Aquí se mantiene la configuración y el asistente para guardar el token.

## Instalación

```powershell
npm install -g @playwright/mcp@0.0.83
```

## Uso en OpenCode

Con Google Chrome instalado, ábrelo desde PowerShell con un perfil separado.
El MCP se conectará a ese perfil y podrá usar sus pestañas y cookies:

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="$env:TEMP\chrome-cdp"
```

Copia la entrada `mcp.servers.playwright` de la [plantilla de OpenCode V2](../opencode.json.example).
Usa `npm root -g` para encontrar la ruta a `@playwright/mcp/cli.js` y ajusta
también la carpeta de `--output-dir`. Comprueba el registro con `opencode mcp list`.

Si prefieres Chromium sin abrir Chrome, sigue la [instalación rápida del kit](../README.md#instalación-rápida-del-kit-en-opencode).

### Usar las pestañas de Brave en Linux

Instala **Playwright Extension** en el perfil de Brave que quieras usar. En la entrada
`mcp.servers.playwright` de OpenCode, inicia `@playwright/mcp/cli.js` con
`--extension --executable-path /usr/bin/brave` (ajusta la ruta según `command -v brave`).
Configura `environment.PLAYWRIGHT_MCP_EXTENSION_TOKEN` como
`"{file:~/.config/opencode/playwright-extension.token}"` y `disabled` como `true`.

Haz clic en el icono de la extensión, copia el valor de **Token** y, desde la raíz
del repositorio, ejecuta `fish playwright-mcp/guardar-token.fish`. Puedes pegar
el valor solo o la línea `PLAYWRIGHT_MCP_EXTENSION_TOKEN=…`. Si OpenCode ya está
abierto, usa `/reload` antes de activar `playwright` en `/mcps`.

### Usar Firefox del sistema en Linux

En `mcp.servers.playwright.command`, conserva Node y `@playwright/mcp/cli.js`.
Sustituye los argumentos de Brave o Chrome por estos y quita el token de la extensión de esa entrada:

```json
["--browser", "moz-firefox", "--executable-path", "/usr/bin/firefox", "--user-data-dir", "/ruta/privada/al/perfil"]
```

Usa la ruta de tu Firefox y una carpeta privada con ruta absoluta para el perfil de Playwright.
El MCP abre una ventana de Firefox con ese perfil y lo reutiliza entre ejecuciones.
Para iniciar sesión en Gmail manualmente, desconecta el MCP y abre el mismo perfil en Firefox normal:

```sh
firefox --new-instance --profile "/ruta/privada/al/perfil" --new-window "https://mail.google.com/mail/u/0/"
```

Una vez en la bandeja de entrada, cierra esa ventana **sin cerrar la sesión de Google**.
Ya puedes volver a conectar el MCP: Firefox necesita que el perfil esté libre para abrirlo.

## Reducir tokens
El paquete oficial no se modifica. Usa solo el servidor de navegador para tareas web, evita capturas repetidas, consulta elementos concretos y verifica el resultado. En el kit portátil, `mcp-ia list-names playwright` evita esquemas innecesarios y `mcp-ia call-compact playwright <herramienta> <args>` conserva el resultado completo localmente y devuelve un resumen sin base64. No habilites otros MCP innecesarios en la sesión. Para mantener páginas abiertas, usa un cliente persistente; las llamadas de terminal son independientes.
