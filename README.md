# MCP Servers para OpenCode

Colección de servidores [MCP](https://modelcontextprotocol.io/) usados con OpenCode
para automatizar **VMware**, **Cisco Packet Tracer**, **Playwright** y una **VM invitada**.
También puedes conectar el [escritorio Linux](#escritorio-linux-opcional) por separado.

Para instalar los cuatro MCP juntos, usa el [kit portátil](mcp-portatil/README.md). Para Packet Tracer 9.0.1, sigue la [guía de Cisco: instalación, conexión y primera topología](mcp-portatil/cisco/README.md).

| MCP | Tipo | Lenguaje | Qué hace |
|---|---|---|---|
| `vmware-visual-mcp` | local (stdio) | Python | Localiza/enfoca la ventana de VMware Workstation, captura pantalla, mueve ratón y teclado del host. |
| `windows-control-mcp` | remoto (HTTP) | Python | Corre dentro de Windows: PowerShell, archivos, portapapeles, capturas y control real del escritorio del invitado. |
| `cisco-pt-mcp` | local (stdio) | TypeScript/Node | Controla Packet Tracer vía su API de scripting y un puente HTTP: crear topologías, configurar PCs/IOS, ping, capturas. |
| `playwright-mcp` | local (stdio) | Node (npm) | Navegador real vía CDP; solo se versiona la configuración (paquete oficial `@playwright/mcp`). |
| [`computer-use-linux`](https://github.com/agent-sh/computer-use-linux) | local (stdio) | Rust | Lee controles accesibles y usa el ratón y el teclado de la sesión gráfica de Linux. |

## Estructura

```
vmware-visual-mcp/        server.py + requirements.txt
windows-control-mcp/         server.py + deploy.py + requirements.txt
cisco-pt-mcp/             src/ (TS) + dist/ (JS compilado) + pt-extension/
playwright-mcp/           README + package.json (config del paquete oficial)
computer-use-linux/       Ejemplo de configuración para Linux
opencode.json.example     Configuración de los 4 MCP para Windows
```

## Requisitos para Windows

- Windows 10/11
- Python 3.11+ (los MCP Python usan `mcp`, `pyautogui`, `psutil`, `pillow`, `pytesseract`)
- Node.js 20+ (para `cisco-pt-mcp` y `playwright-mcp`)
- VMware Workstation, Cisco Packet Tracer 8.x, Google Chrome

## Instalación en Windows

```powershell
# MCP Python (repetir por cada uno)
cd vmware-visual-mcp
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# MCP TypeScript
cd cisco-pt-mcp
npm install
npm run build

# Playwright
npm install -g @playwright/mcp@0.0.83
```

En Packet Tracer hay que cargar la extensión de `cisco-pt-mcp/pt-extension/`
(`main.js` + `interface/bridge.html`) desde *Extensions → Scripting → Run*.

## Configuración de OpenCode en Windows

En [opencode.json.example](opencode.json.example) están las cuatro entradas para
`mcp.servers` de OpenCode V2. Copia solo las que uses a tu configuración y ajusta
las rutas. Para `windows-control-mcp`, define `GUEST_MCP_URL` (la URL del invitado,
incluida la ruta `/mcp`) y `GUEST_MCP_TOKEN` en el entorno de OpenCode.

## Escritorio Linux (opcional)

[`computer-use-linux`](https://github.com/agent-sh/computer-use-linux) es un
proyecto de `agent-sh`. Trabaja en la sesión gráfica actual y comparte su ratón,
teclado y foco. Para leer botones o campos sin tomar capturas, obtén el `window_id`
con `list_windows` y pásalo a `get_app_state` con `include_screenshot: false`.
Los juegos y otras interfaces que no exponen controles de accesibilidad pueden
requerir una imagen.

Si aún no tienes el ejecutable, instálalo con Node.js 18 o posterior:

```sh
npm install -g @avifen/computer-use-linux@0.7.67
```

Desde una terminal de tu escritorio, comprueba qué funciones están disponibles
con `computer-use-linux doctor`. Si el servidor aún no aparece en `opencode mcp list`,
puedes registrarlo así:

```sh
opencode mcp add computer-use-linux --global -- "$(command -v computer-use-linux)" mcp
opencode mcp list
```

Si prefieres conectarlo solo cuando lo necesites, usa en su lugar la
[entrada desactivada por defecto](computer-use-linux/opencode.json.example)
y actívala desde `/mcps`.

## Seguridad

- `windows-control-mcp` usa un **bearer token**. No subas `token.txt` ni `.env`
  (ya están en `.gitignore`); genera uno nuevo con `deploy.py`.
- `cisco-pt-mcp` abre un puente HTTP local en `PT_MCP_PORT` (por defecto 37101):
  no lo expongas fuera de `localhost`.
- Las carpetas `evidence/`, `logs/` y las capturas pueden contener datos de tu
  red; están excluidas del repo.

## Licencia

MIT.

## Eficiencia de tokens
Usa únicamente los MCP necesarios para cada tarea. Para Cisco, usa lotes y resúmenes; para Windows, PowerShell con salidas acotadas y `save_evidence` + `generate_manual` con la misma sesión. Para Playwright y otros MCP desde terminal, el kit admite `list-names` y `call-compact`. Las capturas originales se guardan localmente; envía imágenes solo cuando necesites interpretarlas. No confundas evidencia con verificación funcional. No se han medido tokens ni validado integraciones reales tras estos cambios.
