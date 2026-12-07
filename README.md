# MCP Servers para OpenCode

El **kit portátil** incluye los servidores [MCP](https://modelcontextprotocol.io/)
para Playwright, Cisco Packet Tracer, VMware y una VM Windows. Si solo quieres
controlar tu escritorio Linux, ve directamente a [instalar `computer-use-linux`](#escritorio-linux-opcional).

## Instalación rápida del kit en OpenCode

1. Necesitas **Node.js 22 o posterior y npm**. [Descarga el ZIP](https://github.com/njua4551-commits/MCP/archive/refs/heads/main.zip), descomprímelo y abre una terminal en la carpeta `mcp-portatil/`.
2. Ejecuta `npm ci`. Si vas a usar **Playwright**, ejecuta también `npx playwright install chromium`.
3. Ejecuta `node mcp.mjs config opencode` para generar la configuración de los cuatro. Si solo quieres uno, indica su nombre; por ejemplo, `node mcp.mjs config opencode playwright`.
4. El comando imprime la configuración. Copia las entradas de `mcp.servers` al mismo apartado de tu `opencode.json` o `opencode.jsonc`, conserva las entradas que ya tengas y comprueba el registro con `opencode mcp list`.

Para **Cisco**, abre Packet Tracer y [conecta el puente](mcp-portatil/cisco/README.md#2-conectar-packet-tracer). Para **VMware**, el host necesita Python y `vmrun`; para la **VM Windows**, necesitas un servicio activo, su URL y su token. La [guía del kit](mcp-portatil/README.md#qué-necesita-cada-servidor) explica cómo conectar cada uno.

## Qué hace cada MCP

| MCP | Tipo | Lenguaje | Qué hace |
|---|---|---|---|
| `vmware` (kit) / `vmware-visual-mcp` (Windows) | local (stdio) | Python | El kit gestiona las VM con `vmrun`. La versión visual controla la ventana de Workstation, el ratón y el teclado del host. |
| `windows-control-mcp` | stdio en el kit, HTTP en la VM | Python | Corre dentro de Windows: PowerShell, archivos, portapapeles, capturas y control del escritorio del invitado. |
| `cisco-pt-mcp` | local (stdio) | TypeScript/Node | Controla Packet Tracer vía su API de scripting y un puente HTTP: crear topologías, configurar PCs/IOS, ping, capturas. |
| `playwright` | local (stdio) | Node (npm) | El kit abre Chromium con un perfil aislado. La configuración manual conecta Chrome por CDP. Ambos usan el paquete oficial `@playwright/mcp`. |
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

## Requisitos para la instalación manual en Windows

- Windows 10/11
- Python 3.11+ (los MCP Python usan `mcp`, `pyautogui`, `psutil`, `pillow`, `pytesseract`)
- Node.js 20+ (para `cisco-pt-mcp` y `playwright-mcp`)
- Según el MCP que elijas: VMware Workstation, Cisco Packet Tracer o Google Chrome.

## Instalación manual en Windows (sin el kit)

Desde la raíz del repositorio, ejecuta solo los comandos del MCP que quieras:

```powershell
# VMware (en el host)
python -m venv .\vmware-visual-mcp\.venv
.\vmware-visual-mcp\.venv\Scripts\python.exe -m pip install -r .\vmware-visual-mcp\requirements.txt

# Cisco
npm --prefix .\cisco-pt-mcp install
npm --prefix .\cisco-pt-mcp run build

# Playwright
npm install -g @playwright/mcp@0.0.83
```

Para Cisco, [carga la extensión en Packet Tracer](cisco-pt-mcp/INSTALAR.md#3-bridge-dentro-de-packet-tracer-file-script-module).
Para Playwright, [abre Chrome con CDP](playwright-mcp/README.md#uso-en-opencode).
El [servicio de control de Windows](windows-control-mcp/README.md) se ejecuta dentro de la VM.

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
