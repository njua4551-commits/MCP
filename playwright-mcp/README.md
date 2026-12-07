# playwright-mcp

Este MCP **no es código propio**: es el paquete oficial de Playwright
([`@playwright/mcp`](https://github.com/microsoft/playwright-mcp)), instalado
globalmente con npm. Por eso aquí solo se versiona la configuración, no el código.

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

## Reducir tokens
El paquete oficial no se modifica. Usa solo el servidor de navegador para tareas web, evita capturas repetidas, consulta elementos concretos y verifica el resultado. En el kit portátil, `mcp-ia list-names playwright` evita esquemas innecesarios y `mcp-ia call-compact playwright <herramienta> <args>` conserva el resultado completo localmente y devuelve un resumen sin base64. No habilites otros MCP innecesarios en la sesión. Para mantener páginas abiertas, usa un cliente persistente; las llamadas de terminal son independientes.
