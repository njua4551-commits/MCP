# Servidores MCP para OpenCode y otros agentes

Usa el mismo [kit MCP](mcp-portatil/README.md) desde **Linux, Windows o macOS**.
OpenCode es el cliente predeterminado. También sirve con agentes que admiten
MCP por **stdio**, **Streamable HTTP** o que pueden ejecutar comandos en una terminal.

## Instalación rápida del kit en OpenCode

**Siete MCP en Windows:** desde la raíz del repositorio, con Node.js 22+ y `uv`, ejecuta `.\mcp-portatil\install-windows.ps1` en PowerShell. Instala los controladores nativos y genera el perfil de activación manual. En Linux puedes generar el perfil equivalente con `node mcp-portatil/mcp.mjs config opencode all`. [Requisitos, escritorios y pruebas](mcp-portatil/README.md#perfil-de-siete-mcp).

1. Necesitas **Node.js 22 o posterior y npm**. [Descarga el ZIP](https://github.com/njua4551-commits/MCP/archive/refs/heads/main.zip), descomprímelo y abre una terminal en la carpeta `mcp-portatil/`.
2. Ejecuta `npm ci`. Para controlar el **escritorio**, [instala el controlador de tu sistema](mcp-portatil/README.md#escritorio-nativo). Para **Playwright**, ejecuta `npx playwright install chromium`.
3. Pide solo lo que vas a usar. Por ejemplo, `node mcp.mjs config opencode desktop playwright` genera la configuración para escritorio y navegador. El comando corto `node mcp.mjs config` conserva el conjunto original: Playwright, Cisco, VMware e invitado Windows.
4. El comando imprime la configuración. Copia las entradas de `mcp.servers` al mismo apartado de tu `opencode.json` o `opencode.jsonc`, conserva las entradas que ya tengas y comprueba el registro con `opencode mcp list`.

Para **Cisco**, abre Packet Tracer y [conecta el puente](mcp-portatil/cisco/README.md#2-conectar-packet-tracer). Para **VMware**, el host necesita Python y `vmrun`; para la **VM Windows**, necesitas un servicio activo, su URL y su token. La [guía del kit](mcp-portatil/README.md#qué-necesita-cada-servidor) explica cómo conectar cada uno.

Si abres OpenCode **en la raíz de este repositorio**, [opencode.jsonc](opencode.jsonc)
ya contiene las seis entradas del kit, desactivadas. Tras instalar los requisitos,
activa la que necesites en `/mcps`. En la terminal de OpenCode cada chat nuevo
empieza con los MCP apagados. El complemento guarda los nombres de los MCP
activos por sesión y restaura la selección al volver al chat, incluso tras reiniciar.
El servidor opcional `percepcion` conserva el estado definido en la configuración
y los cambios manuales; cambiar de chat no lo desconecta.
Si abres varios chats en el mismo directorio, comparten las conexiones: se aplica
la selección del chat en primer plano. Para otros proyectos usa la configuración
generada con rutas absolutas. [Claude, Codex, Cursor, VS Code y otros clientes](mcp-portatil/README.md#conectar-un-cliente) · [Conectar desde otro equipo por HTTP](mcp-portatil/README.md#clientes-http-y-otro-equipo).

## Qué hace cada MCP

| MCP | Tipo | Lenguaje | Qué hace |
|---|---|---|---|
| `github` | stdio → HTTP oficial | Node | [Adaptador con campos seleccionables](mcp-portatil/README.md#consultas-compactas) para archivos, commits, pull requests y Actions. |
| `vmware` / `vmware-visual-mcp` | local (stdio) | Python | `vmware` gestiona Workstation en Windows/Linux y Fusion en Mac. La versión visual controla la ventana de Workstation en un host Windows. |
| `windows-vm` / `windows-sistema` | HTTP en la VM / stdio local | Python | PowerShell, archivos, servicios, portapapeles y capturas en el invitado (`windows-vm`) o en el propio Windows (`windows-sistema`). |
| `cisco-packet-tracer` | local (stdio) | TypeScript/Node | Controla Packet Tracer vía su API de scripting y un puente HTTP: crear topologías, configurar PCs/IOS, ping, capturas. |
| `playwright` | local (stdio) | Node (npm) | El kit abre Chromium con un perfil aislado. La configuración manual conecta Chrome por CDP. Ambos usan el paquete oficial `@playwright/mcp`. |
| `desktop` | local (stdio) | Nativo de cada sistema | Selecciona `computer-use-linux`, Windows-MCP o Peekaboo y controla la sesión gráfica del equipo donde se inicia. Las herramientas y los efectos visuales dependen del controlador. |
| `video-editor` | local (stdio) | Node + FFmpeg | Edición acotada por raíz autorizada, vista previa, subtítulos, audio, render reproducible, Whisper local y proyecto MLT para Kdenlive. |

La [prueba de portabilidad](mcp-portatil/tests/portabilidad.py) se ejecuta en
[Linux, Windows y macOS](https://github.com/njua4551-commits/MCP/actions/workflows/portabilidad.yml).
Comprueba conexiones y catálogos; el navegador también abre una página. Para validar una
topología o una VM real necesitas Packet Tracer o VMware en el equipo correspondiente.

## Estructura

```
vmware-visual-mcp/        server.py + requirements.txt
windows-control-mcp/         server.py + deploy.py + requirements.txt
cisco-pt-mcp/             src/ (TS) + dist/ (JS compilado) + pt-extension/
playwright-mcp/           Configuración y lanzador privado de Firefox
computer-use-linux/       Escritorios virtuales, vista previa y configuración Linux
video-editor-mcp/          Edición segura por stdio con FFmpeg, Whisper y MLT
opencode.json.example     Configuración de los 4 MCP para Windows
```

## Requisitos para la instalación manual en Windows

- Windows 10/11
- Python 3.11+ (los MCP Python usan `mcp`, `pyautogui`, `psutil`, `pillow`, `pytesseract`)
- Node.js 20+ (para `cisco-packet-tracer` y `playwright-mcp`)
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
las rutas. Para `windows-vm`, define `GUEST_MCP_URL` (la URL del invitado,
incluida la ruta `/mcp`) y `GUEST_MCP_TOKEN` en el entorno de OpenCode.

## Escritorio Linux (opcional)

Para trabajar sin mover el cursor ni cambiar la ventana activa, usa los
[escritorios privados y Firefox en segundo plano](computer-use-linux/README.md).
`linux-virtual` asigna un escritorio por sesión de OpenCode aunque coincidan
los nombres. Puedes abrir aplicaciones instaladas y verlas con `mcp-ver`.

### Control de la sesión real

Si ya tienes este MCP configurado y ves sus bordes de color, puedes seguir
usándolo como hasta ahora. `desktop` reutiliza el mismo ejecutable en Linux;
elige una sola de las dos entradas para controlar esa sesión.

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
opencode mcp add linux-real --global -- "$(command -v computer-use-linux)" mcp
opencode mcp list
```

Si prefieres conectarlo solo cuando lo necesites, usa en su lugar la
[entrada `linux-real` desactivada por defecto](computer-use-linux/opencode.json.example)
y actívala desde `/mcps`.

## Seguridad

- `windows-vm` usa un **bearer token**. Guarda `token.txt` fuera del repositorio.
- `cisco-packet-tracer` abre un puente HTTP local en `PT_MCP_PORT` (por defecto 37101):
  no lo expongas fuera de `localhost`.
- Las carpetas `evidence/`, `logs/` y las capturas pueden contener datos de tu
  red; están excluidas del repo.

## Licencia

MIT.

## Eficiencia de tokens
Usa únicamente los MCP necesarios para cada tarea. Para Cisco, usa lotes y resúmenes; para Windows, PowerShell con salidas acotadas y `save_evidence` + `generate_manual` con la misma sesión. Para Playwright y otros MCP desde terminal, el kit admite `list-names` y `call-compact`. Las capturas originales se guardan localmente; envía imágenes solo cuando necesites interpretarlas. No se han medido tokens.
