# MCP portátil

Un mismo lanzador para **OpenCode** y otros agentes. Separa el equipo del cliente del equipo que tiene el escritorio, Packet Tracer, VMware o el servicio Windows. Si son el mismo equipo, usa **stdio**; si son dos, puedes conectar por **Streamable HTTP**.

## En otro equipo

Descomprime el kit en una carpeta permanente. Desde esa carpeta, con **Node.js 22+ y npm**:

```sh
npm ci
npx playwright install chromium
node mcp.mjs config opencode playwright
```

Chromium solo es necesario para Playwright. En Linux sin bibliotecas de navegador, usa `npx playwright install --with-deps chromium` en una distribución compatible. Si Ubuntu muestra `No usable sandbox!`, instala [Google Chrome para Linux](https://www.google.com/chrome/) con su paquete oficial. El kit usa ese Chrome automáticamente cuando AppArmor restringe los espacios de nombres, y conserva el aislamiento del navegador. Si ya tienes otro Chromium autorizado por tu sistema, indica su ruta absoluta en `PLAYWRIGHT_MCP_EXECUTABLE_PATH`.

Para habilitar el comando corto `mcp-ia` desde cualquier directorio: `npm link` (o usa `node` y la ruta completa a `mcp.mjs`).

## Perfil de siete MCP

Desde el repositorio completo, con Node.js 22+ y `uv` en Windows x64:

```powershell
.\mcp-portatil\install-windows.ps1
```

Instala Chromium, Windows-MCP 0.9.1 (Python 3.14), el control local (Python 3.13) y [agent-workspace-windows 0.3.0](https://github.com/agent-sh/agent-workspace-windows/releases/tag/v0.3.0) con SHA-256 comprobado. Escribe `%USERPROFILE%\.config\opencode\opencode.jsonc` si no hay configuración; si ya existe, genera `mcp-portatil\opencode.windows.generated.json` para integrar `mcp.servers` y `permissions`. `-ConfigureOnly` regenera el perfil con dependencias ya instaladas.

En Linux instala [los controladores de escritorio](../computer-use-linux/README.md) y genera las entradas con `node mcp.mjs config opencode all` desde el kit. El perfil `all` de OpenCode deja los siete en activación manual (`/mcps`) y usa Code Mode.

| Función | Linux | Windows |
|---|---|---|
| Escritorio oculto | `linux-virtual`: X11 privado | `windows-virtual`: escritorio Win32 privado, sin WSL |
| Pantalla visible | `linux-real`: computer-use-linux | `windows-real`: Windows-MCP, sesión interactiva |
| Navegador | `playwright` | Chromium aislado sin ventana; árbol bajo pedido con `browser_snapshot` |
| GitHub | `github` | Las mismas 14 herramientas. Configura `MCP_GITHUB_TOKEN_FILE` o `GITHUB_PERSONAL_ACCESS_TOKEN`; en Windows también se admite `%USERPROFILE%\.config\opencode\github-mcp.token` |
| Packet Tracer | `cisco-packet-tracer` | Instala Packet Tracer e importa `cisco\MCP-Bridge.pts` en el equipo donde se ejecuta el MCP |
| Virtualización | `vmware` | Workstation con `vmrun` en el **host** y `VMWARE_VMS_DIR` si las VM están fuera de `Documents\Virtual Machines`. VMware Tools en un invitado no es Workstation |
| Control de Windows | `windows-vm` (invitado) / `windows-sistema` (local) | El perfil genera `windows-sistema` solo en Windows sin invitado configurado. En Linux o con ajustes remotos genera `windows-vm`. |

El kit acepta `cisco-pt-mcp` y `windows-control-mcp` como alias. Para actualizar el nombre visible en un perfil existente, renombra las claves de `mcp.servers` en lugar de duplicarlas.

En ambos escritorios privados, OpenCode separa los espacios por sesión. Omite `id` o usa un alias. `workspace_start` requiere `acknowledge_hidden_workspace: true`. En Windows usa `workspace_launch_app` con `command: "notepad.exe"` y `args` separados; en Linux `command: ["programa", "argumento"]`. Usa perfiles propios en aplicaciones de instancia única. En Windows la entrada y el portapapeles del agente son privados; la compatibilidad de controles depende de la aplicación. Prefiere `workspace_list_windows` y `workspace_ui_*`; `workspace_observe` en Windows incluye imagen. `workspace_batch` no captura por defecto. Termina con `workspace_stop`.

## Conectar un cliente

Genera el formato **en el equipo donde corre el cliente**. El resultado contiene las rutas locales correctas a Node y al kit, sin contraseñas. Fusiona las entradas con el archivo existente; vuelve a generarlas si mueves el kit.

| Cliente | Comando | Destino |
|---|---|---|
| **OpenCode V2** | `node mcp.mjs config opencode desktop playwright` | Fusiona `mcp.servers` con `opencode.json(c)` y comprueba el estado en `/mcps` o `opencode mcp list` una vez cargado el proyecto |
| Claude Code, Claude Desktop, Cursor, Gemini CLI y clientes con `mcpServers` | `node mcp.mjs config json` | `.mcp.json` de Claude Code, `claude_desktop_config.json`, `~/.cursor/mcp.json` o `~/.gemini/settings.json` |
| VS Code / Code - OSS | `node mcp.mjs config vscode` | `MCP: Open User Configuration` o `.vscode/mcp.json` |
| Codex CLI | `node mcp.mjs config codex` | `~/.codex/config.toml` |

Puedes seleccionar servidores: `node mcp.mjs config codex playwright cisco-packet-tracer`. Para otro cliente stdio, el ejecutable es Node y los argumentos son **tres entradas separadas**: la ruta absoluta a `mcp.mjs`, `serve` y el nombre del servidor.

`node mcp.mjs config` imprime la configuración OpenCode de los cuatro servidores originales. `desktop`, `github` y `vmware-visual-mcp` se añaden **por nombre**. La configuración de Codex incluye `env_vars` para heredar por nombre los ajustes del servidor, sin copiar sus valores.

### Escritorio nativo

Instala **solo la fila de tu sistema**, en el equipo que vas a controlar:

| Sistema del escritorio | Instalación del controlador externo | Requisitos |
|---|---|---|
| Linux | `npm install -g @avifen/computer-use-linux@0.7.67` | Sesión gráfica Wayland/X11. Si ya lo usas, aprovecha la instalación existente. Comprueba `computer-use-linux doctor`. |
| Windows 10/11 | `uv tool install --python 3.14 windows-mcp==0.9.1` | [uv](https://docs.astral.sh/uv/) y una sesión interactiva. Usa las API de accesibilidad de Windows. |
| macOS 15+ | `npm install -g @steipete/peekaboo@4.9.11` | Concede **Accesibilidad** al controlador; para capturas, también **Grabación de pantalla**. Comprueba `peekaboo permissions status`. |

En los tres: `node mcp.mjs list-names desktop` pide el catálogo **sin mover el ratón**. Después registra `node mcp.mjs config opencode desktop` o el formato de tu cliente. Si el agente gráfico tiene un `PATH` distinto del de tu terminal, define `MCP_DESKTOP_BIN` con la **ruta absoluta al ejecutable** en el entorno del servidor. No necesita argumentos ni comillas adicionales dentro del valor.

Los nombres de las herramientas, las aplicaciones accesibles y el indicador de actividad dependen del controlador. En Linux se conserva el indicador de [`computer-use-linux`](https://github.com/agent-sh/computer-use-linux); en Windows y Mac se usan [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) y [Peekaboo](https://github.com/openclaw/Peekaboo), respectivamente. Una sesión gráfica y sus permisos siguen siendo necesarios para operar el escritorio.

### Clientes HTTP y otro equipo

Un agente que acepte **Streamable HTTP con cabecera Bearer** puede usar cualquiera de los seis servidores sin instalar Node en el cliente. En el equipo que tiene la aplicación, instala los requisitos del MCP y [uv](https://docs.astral.sh/uv/); proporciona `MCP_PROXY_AUTH_TOKEN` mediante el entorno (usa un secreto aleatorio). Por ejemplo:

```sh
node mcp.mjs http vmware 8766
```

El lanzador inicia [`mcp-proxy` 0.15.2](https://github.com/sparfenyuk/mcp-proxy) en `127.0.0.1`, exige el token y sirve **un MCP por puerto**. La primera ejecución descarga el adaptador. Detén el servicio con Ctrl+C. Para conectarte desde **otro ordenador** con acceso SSH a ese equipo, ejecuta en el cliente `ssh -N -L 8766:127.0.0.1:8766 usuario@equipo`. Con el túnel abierto, la configuración de OpenCode en el cliente es:

```json
{
  "mcp": { "servers": { "vmware-remoto": {
    "type": "remote", "url": "http://127.0.0.1:8766/mcp", "oauth": false,
    "headers": { "Authorization": "Bearer {env:MCP_PROXY_AUTH_TOKEN}" }
  } } }
}
```

Pon el mismo secreto en el entorno del cliente. En otro agente usa esa URL y cabecera en su formato de MCP remoto. Así, por ejemplo, un Mac puede usar la versión visual exacta de VMware que corre en Windows, o Windows puede controlar el escritorio Linux. Un chat web sin conector, terminal ni acceso al servidor no puede usar el kit; un servicio en la nube no ve el `localhost` de tu PC. Las rutas de capturas y archivos devueltas por un MCP remoto pertenecen al equipo que lo ejecuta.

## Usar desde una terminal

```sh
mcp-ia list playwright
mcp-ia call playwright browser_navigate '{"url":"https://example.com"}'
mcp-ia call cisco-packet-tracer pt_status
mcp-ia call vmware vm_list
mcp-ia call windows-vm get_system_info
mcp-ia list-names desktop
```

`list` devuelve los nombres y esquemas en JSON. `call` acepta `{}` por defecto, un objeto JSON como argumento o `-` para leerlo de stdin (útil en Windows). Los errores de herramienta dan código de salida distinto de cero. Cada `call` abre una sesión nueva; para mantener las pestañas entre operaciones usa el servidor desde un cliente MCP persistente.

## Qué necesita cada servidor

- **`github`**: `node mcp.mjs config opencode github`. Define `MCP_GITHUB_TOKEN_FILE` (ruta absoluta a un archivo privado) o `GITHUB_PERSONAL_ACCESS_TOKEN` en el entorno. El adaptador conecta con `https://api.githubcopilot.com/mcp/` y solicita las 14 herramientas de `remote.mjs`, incluidas las de escritura. Los permisos dependen del token.
- **`playwright`**: Chromium headless, con un perfil aislado por cliente. Detecta el navegador instalado por Playwright. Opcionales: `PLAYWRIGHT_MCP_EXECUTABLE_PATH`, `PLAYWRIGHT_BROWSERS_PATH`, `PLAYWRIGHT_MCP_OUTPUT_DIR`. La salida predeterminada está en `mcp-portatil/playwright`, dentro del directorio temporal del sistema.
- **`cisco-packet-tracer`**: Packet Tracer y el servidor deben compartir el mismo `localhost`. Lo más rápido: `Extensions → Scripting → Configure PT Script Module → Add` e importa `cisco/MCP-Bridge.pts` (ya trae el módulo, la interfaz y los permisos). Si prefieres montarlo a mano, en `Extensions → Scripting → Edit File Script Module` carga `main.js`, `runcode.js` y `interface/bridge.html` de `cisco/pt-extension/`; guarda y vuelve a abrir el `.pkt`. Después, `Extensions → MCP Bridge`, conecta al puerto `37101`. `pt_status` debe indicar `packetTracerConnected: true`; `listening: true` por sí solo no basta. Si cambias `PT_MCP_PORT` o `PT_MCP_TOKEN`, ajusta también la extensión. `pt_capture` solicita un PNG del lienzo a la API de Packet Tracer; en Windows también puede capturar la ventana.
- **`vmware`**: se ejecuta en el **host** con Python 3 y `vmrun` de Workstation (Windows/Linux) o Fusion (macOS). Busca `vmrun` en el `PATH` y en las rutas del fabricante. `VMWARE_VMS_DIR` selecciona la carpeta de las máquinas. Puedes fijar `MCP_PYTHON`, `VMRUN` y `VMWARE_HOST_TYPE` (`ws`/`fusion`). `vm_run_cmd` actúa en un invitado Windows con VMware Tools y las credenciales `VMWARE_GUEST_USER` y `VMWARE_GUEST_PASS`.
- **`vmware-visual-mcp`**: requiere un **host Windows** y el repositorio completo. Sigue los dos [comandos de instalación en PowerShell](../README.md#instalación-manual-en-windows-sin-el-kit) de VMware. El lanzador encuentra ese entorno. En otros hosts usa `vmware` + `desktop` para sus propias ventanas, o el MCP visual de un Windows por HTTP.
- **`windows-vm`** conecta al servicio del invitado por HTTP con Bearer. **`windows-sistema`** ejecuta `server.py --stdio` en el propio Windows. Para controlar la pantalla visible, la sesión debe estar desbloqueada. **`windows-virtual`** es un escritorio privado, no una máquina virtual.
- **`desktop`**: [instala el controlador nativo](#escritorio-nativo) en el sistema que tiene la sesión gráfica.

### Consultas compactas

El servidor selecciona los datos antes de enviarlos al cliente. Esto también funciona desde la IA, sin usar `call-compact`.

- **GitHub**: `get_file_contents` devuelve nombre y tipo en directorios; los archivos conservan su contenido. `list_commits` pide `sha,commit` y `list_pull_requests` pide `number,title,state,draft`. Usa `fields` para elegir columnas o `compact: false` para recuperar la respuesta original.
- **VMware**: `vm_state` admite `{"vm":["Servidor","Cliente"]}` (hasta 100 nombres o rutas `.vmx`) y consulta `vmrun list` una sola vez por lote. `vm_list` con `compact: true` agrupa los nombres por estado. `VMWARE_COMPACT=1` lo activa por defecto. Para iniciar el servidor directamente: `python3 -B -X utf8 vmware/server.py`.
- **Cisco**: `PT_MCP_NETWORK_VIEW=topology` omite la lista de puertos por defecto. [Vistas y filtros](../cisco-pt-mcp/README.md#operaciones-compactas).
- **Windows**: el adaptador activa `compact` en `list_dir`, `list_services` y `list_windows`. Usa `compact: false` para ver detalles. Con servicios antiguos reduce las columnas localmente; [los filtros nuevos y la paginación](../windows-control-mcp/README.md#herramientas) requieren actualizar el invitado.

### Conectar otro cliente a una VM existente

En el equipo del cliente, crea `~/.mcp-portatil/` (en Windows, dentro de tu carpeta de usuario). Guarda ahí `last_ip.txt` con la IP del invitado y `token.txt` con el token del servicio, legible solo por tu usuario. El adaptador usa `http://IP:8765/mcp`. En la instalación Linux original reutiliza los archivos de `~/.local/share/mcp/guest-vmware-mcp/` si no existe `~/.mcp-portatil/`.

Para otra URL o HTTPS, configura **en el entorno del servidor** `MCP_GUEST_URL` y `MCP_GUEST_TOKEN_FILE` (ruta absoluta), o `MCP_GUEST_TOKEN`. También puedes fijar `MCP_GUEST_DIR` para el par de archivos. Si no defines estos ajustes del kit, se admite también el par anterior `GUEST_MCP_URL` + `GUEST_MCP_TOKEN`. Si el cliente filtra variables heredadas, decláralas en su configuración. Para instalar el servicio en un invitado nuevo, consulta la [guía de Windows](../windows-control-mcp/README.md#instalar-en-otro-windows). La VM debe admitir la conexión desde ese host.

## Reproducir la demo de Cisco

[Instalación paso a paso de Cisco, prueba de conexión y archivos de ejemplo](cisco/README.md).

Con un `.pkt` vacío y el bridge conectado, ejecuta `node cisco/probar-lan.mjs` desde el kit. Crea 6 PC y 2 impresoras conectados a un switch, lee de vuelta las 8 conexiones y comprueba el ping de PC1 a PC2. Si ya hay dispositivos, solo verifica si coinciden con esa LAN.

Para la segunda escena, pide a la IA: «Añade un AccessPoint-PT conectado a SW1 y 4 Laptop-PT con `wifi: true`. Configúralos en Wireless0 con IP libres de la misma subred y comprueba ping desde cada portátil a PC1». Para la tercera: «Amplía la topología con un HomeRouter-PT-AC, una luz (Light), un ventilador (Fan) y una puerta (Door); verifica su asociación y conectividad antes de dar la práctica por hecha». La interpretación de la guía PDF o su imagen depende del cliente de IA.

## Salidas compactas desde terminal
```sh
mcp-ia list-names playwright
mcp-ia call-compact playwright browser_navigate '{"url":"https://example.com"}'
mcp-ia call-compact cisco-packet-tracer pt_get_network
```
`list-names` muestra únicamente nombres. `call-compact` guarda el resultado completo en un directorio temporal privado, extrae las imágenes a archivos y devuelve hasta 4000 caracteres de texto en total, rutas y avisos de truncamiento. Los comandos anteriores `list` y `call` siguen intactos. Este modo funciona al invocar desde terminal, no modifica respuestas del protocolo MCP directo. Protege y elimina manualmente los resultados temporales cuando termines; pueden contener información sensible. Para Playwright usa cliente persistente para mantener sesión. Selecciona únicamente servidores necesarios al generar configuración. En VMware, las capturas ya no se sobrescriben y las salidas extensas de vm_run_cmd se conservan localmente.
