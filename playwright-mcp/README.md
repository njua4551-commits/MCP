# playwright-mcp

### Búsqueda comercial opcional

`browser_buscar_social` requiere `~/.config/opencode/ventas-firefox.json` privado con `parent` (ID permitido por la política Firefox) y `directory` (ruta exacta). El padre activo usa `accion: abrir` antes de delegar y `cerrar` al terminar. Hasta tres hijos directos `investigacion` activos del mismo directorio, iniciados durante la ventana de 15 minutos, pueden pedir `accion: buscar`, `red: x|threads|instagram` y `consulta` pública breve. No concede el turno general de Firefox. Usa la cola exclusiva, una pestaña propia y una función interna fija; filtra hasta cinco enlaces de publicaciones. Un buscador puede guardar consultas en su historial. No introducir información privada. Se mantienen las restricciones del sitio y los límites del usuario.

La comprobación local requiere `PLAYWRIGHT_SESSION_FILE` explícito y OpenCode V2 con `session_v2` en la ubicación estándar. No protege frente a procesos locales con acceso al mismo usuario. Pruebas: `node test-social.mjs` y `node test-shared.mjs`. Para desactivar, retirar la política comercial y dejar vencer cualquier consulta iniciada.

## OpenCode en Linux: turnos y dos navegadores

Para limitar Firefox por sesión, guardá un arreglo JSON de IDs exactos en
`~/.config/opencode/firefox-sessions.json` (modo 600). Con `[]` se deniega a todos.
Sin archivo se mantiene el comportamiento anterior al arrancar. Para exigir el
archivo incluso al arrancar, definí `PLAYWRIGHT_SESSION_FILE` con su ruta absoluta
en el entorno del coordinador. Si el archivo exigido falta o es inválido, Firefox
queda bloqueado. Chromium sigue disponible. Se verifica el ID que aporta OpenCode
en cada operación; no es aislamiento frente a procesos locales que simulen el cliente.

En la entrada local `playwright` cambiá solo el comando a
`["node", "/ruta/MCP/playwright-mcp/shared.mjs"]`. Conservá el interruptor y
un timeout de ejecución de 180000 ms. Requiere Node 22.15+ o 24+, `flock`,
el lanzador Firefox de abajo, Chromium de Playwright y las dependencias de
`package.json`. Usa el kit local de OpenCode por defecto. Para instalar aquí:

```sh
npm install
npx playwright install chromium
export PLAYWRIGHT_MCP_CLI="$PWD/node_modules/@playwright/mcp/cli.js"
node test-shared.mjs
```

Pasá esa variable también al MCP si usás esta instalación. El coordinador
se comparte por usuario y `XDG_RUNTIME_DIR`, con socket Unix privado, sin
puerto TCP. Los clientes deben enviar `_meta["ai.opencode/sessionID"]`.
Todas las conexiones deben usar el mismo kit, versión y perfil. No mezclar
con lanzadores que usan el perfil directamente. Dot queda independiente.

Para leer HTML público HTTPS usá primero `obscura_leer({url})` sin turno.
El coordinador ejecuta el [lector aislado](../obscura-mcp/README.md) por
consulta. Cola independiente por orden de llegada: 6 lecturas con al menos 4 GiB disponibles,
2 desde 2 GiB y 1 por debajo
(mismos umbrales que Chromium), hasta 32 en espera durante 45 s. No arranca
Chromium ni accede a perfiles. No envíes secretos. Si se agota la cola o
falta contenido dinámico, pedí turno Chromium para páginas públicas permitidas.
No eludas bloqueos ni repitas en bloque consultas que ya dieron resultado.

1. `browser_turn({action:"chromium"})` solo si hace falta JS, interacción o pruebas web.
   Un Chromium sin interfaz, contexto temporal por turno. Admite 4 turnos
   con 4 GiB disponibles, 2 desde 2 GiB y 1 por debajo. Se evalúa al
   admitir, sin expulsar turnos activos. No iniciar sesión ni importar cookies.
2. Para cuentas autorizadas, incluidas redes sociales, usar
   `browser_turn({action:"firefox"})`. Un turno exclusivo; tras adquirirlo
   o cerrar una pestaña, `browser_tabs` con `list` y luego `select` con índice
   verificado o `new`. Reutilizar el perfil y conservar las pestañas ajenas.
   Durante verificación humana usar `hold`, luego `resume` y revalidar destino.
3. `status` informa ocupación. Cola FIFO por navegador, espera predeterminada
   15 s (`wait_ms`: 0–60000); si vence, seguir con trabajo independiente.
   Una sola operación a la vez por sesión. `release` cancela la espera o
   devuelve el turno. Antes de cambiar de navegador, liberar el anterior.
   El agente decide según la tarea y permisos; no se transfieren URLs ni credenciales.
4. Liberar en `finally`, incluso tras error. Exportar resultados autorizados
   antes: se elimina el contexto Chromium y su directorio temporal al liberar.
   El turno vence tras 5 min sin llamadas (salvo `hold`) o desconexión.
   `release` no cierra Firefox. Sin clientes, el coordinador termina tras 15 s.

Los contextos separan almacenamiento web entre agentes de confianza del
mismo usuario; no son una frontera de seguridad para archivos o código local.
Se omiten `browser_run_code_unsafe`, `browser_install` y `browser_close`:
usar herramientas de página, `browser_evaluate` y `release`. Para revertir,
restaurar `firefox-mcp.mjs` como comando cuando no haya tareas activas.
`node test-shared.mjs` prueba dos clientes stdio con perfil ficticio y
servidor de prueba local. `node --test test-idle.mjs` comprueba el reposo.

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

### Firefox en segundo plano

En Linux, `node /ruta/MCP/playwright-mcp/firefox-mcp.mjs` inicia el navegador
bajo demanda en [una pantalla privada](../computer-use-linux/README.md). Usa
Node 22.15+ o 23.5+, Firefox y `@playwright/mcp` 0.0.83. Por defecto busca
`/usr/bin/firefox`, `~/.local/share/opencode/mcp-portatil/node_modules/@playwright/mcp/cli.js`
y el perfil `~/.local/share/opencode/playwright-firefox`. Puedes ajustar las
rutas con `PLAYWRIGHT_FIREFOX`, `PLAYWRIGHT_MCP_CLI` y `PLAYWRIGHT_USER_DATA_DIR`.

El lanzador reutiliza la ventana inicial, omite el código generado y las
instantáneas automáticas, y limita la consola a errores. `browser_snapshot`
y `browser_take_screenshot` siguen disponibles bajo demanda. `mcp-ver`
alterna la vista previa local sin tomar el foco.

**Reposo en el lanzador local.** Tras 10 minutos sin llamadas en curso, se
solicita una recolección de memoria en las páginas HTTP(S), sin recargarlas.
Solo se cierra Firefox si sigue en su única ventana inicial `about:blank`
y desde el inicio solo se han listado pestañas o consultado instantáneas.
La siguiente llamada lo abre con el mismo perfil. El temporizador se ejecuta
una vez por pausa, sin sondeo. No sustituye la limpieza de las pestañas de
cada tarea ni garantiza recuperar toda la RAM de una página abierta.

`PLAYWRIGHT_FIREFOX_IDLE_MS` ajusta el intervalo en milisegundos (`0` desactiva
la limpieza). Se omite con argumentos adicionales, en Dot o con opciones
`PLAYWRIGHT_MCP_*` explícitas salvo `PLAYWRIGHT_MCP_CLI`. El ajuste en memoria
está pensado para `@playwright/mcp` 0.0.83. Tras actualizar, prueba desde la raíz
`node --test playwright-mcp/test-idle.mjs` en Linux con las dependencias del
lanzador; la prueba utiliza un perfil y una pantalla temporales.

### Usar Firefox del sistema en Linux

En `mcp.servers.playwright.command`, conserva Node y `@playwright/mcp/cli.js`.
Sustituye los argumentos de Brave o Chrome por estos y quita el token de la extensión de esa entrada:

```json
["--browser", "moz-firefox", "--executable-path", "/usr/bin/firefox", "--user-data-dir", "/ruta/privada/al/perfil"]
```

Para reutilizar la ventana inicial de Firefox en OpenCode, añade
`--import /ruta/al/MCP/playwright-mcp/reuse-firefox.mjs` entre `node` y
`cli.js` (Node 22.15+ o 23.5+). Dot ya lo incluye. El ajuste se aplica en
memoria a Playwright BiDi persistente de `@playwright/mcp` 0.0.83.
Al actualizar, comprueba con `DEBUG=pw:protocol` que el primer inicio
solo emita un `browsingContext.contextCreated` de nivel superior.

Usa la ruta de tu Firefox y una carpeta privada con ruta absoluta para el perfil de Playwright.
El MCP abre una ventana de Firefox con ese perfil y lo reutiliza entre ejecuciones.
Para iniciar sesión en Gmail manualmente, desconecta el MCP y abre el mismo perfil en Firefox normal:

```sh
firefox --new-instance --profile "/ruta/privada/al/perfil" --new-window "https://mail.google.com/mail/u/0/"
```

Una vez en la bandeja de entrada, cierra esa ventana **sin cerrar la sesión de Google**.
Ya puedes volver a conectar el MCP: Firefox necesita que el perfil esté libre para abrirlo.

## Usar el Firefox local desde ChatGPT (Dot)

El túnel privado de OpenAI permite que un complemento MCP personal de ChatGPT
hable con este equipo sin exponer nada a internet y sin gastar tareas de Codex.

```
Dot (chatgpt.com) → túnel privado → tunnel-client → dot-stdio.mjs
                                                      └── @playwright/mcp → Firefox
```

- `dot-stdio.mjs` usa el lanzador privado con `--shared-browser-context` para
  los clientes de Dot. Dot y OpenCode reutilizan el mismo perfil en turnos
  distintos: cierra el navegador de un servidor antes de abrirlo con el otro.
- Oculta `browser_run_code_unsafe` y quita el parámetro `filename` de
  `browser_find`, `browser_snapshot` y `browser_take_screenshot`, para que Dot
  reciba capturas y snapshots inline y no escriba archivos por ruta.
- Variables opcionales: `PLAYWRIGHT_MCP_CLI`, `PLAYWRIGHT_USER_DATA_DIR`,
  `PLAYWRIGHT_FIREFOX` y `PLAYWRIGHT_EXCLUDED_TOOLS`.

Perfil de túnel: `~/.config/tunnel-client/dot-firefox.yaml` (la clave se lee de
`CONTROL_PLANE_API_KEY`, guardada en el llavero con
`secret-tool lookup application openai-tunnel-client profile dot-firefox`).

```sh
systemctl --user status dot-firefox-tunnel.service
systemctl --user restart dot-firefox-tunnel.service
curl -s http://127.0.0.1:8080/readyz   # ready
```

El servicio vive en `dot-firefox-tunnel.service` (cópialo a
`~/.config/systemd/user/`). El perfil queda reservado mientras Dot tiene
Firefox abierto.

## Reducir tokens
El paquete oficial no se modifica. Usa solo el servidor de navegador para tareas web, evita capturas repetidas, consulta elementos concretos y verifica el resultado. En el kit portátil, `mcp-ia list-names playwright` evita esquemas innecesarios y `mcp-ia call-compact playwright <herramienta> <args>` conserva el resultado completo localmente y devuelve un resumen sin base64. No habilites otros MCP innecesarios en la sesión. Para mantener páginas abiertas, usa un cliente persistente; las llamadas de terminal son independientes.
