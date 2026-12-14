# Windows: `windows-vm` para el invitado y `windows-sistema` para control local

Este servidor controla Windows, no el hipervisor. No admite invitados Linux: usa PowerShell y las API de escritorio de Windows.

## Sesión local del mismo Windows

Usa el [instalador del kit](../mcp-portatil/README.md#perfil-de-siete-mcp) o ejecuta `python server.py --stdio` en un entorno con `requirements.txt`. El proceso habla con su cliente por entrada/salida estándar, sin puerto ni token. Guarda resultados en `%LOCALAPPDATA%\windows-control-mcp` y devuelve listas compactas por defecto. Para acceder desde otro equipo, usa el servicio HTTP de la siguiente sección.

## Instalar en otro Windows

El **agente** puede estar en Windows, Linux o macOS. Ejecuta estos comandos **en el Windows que quieres controlar**, desde esta carpeta, en una sesión iniciada con Python 3.11+:

```powershell
$env:WINDOWS_CONTROL_HOME = Join-Path $env:LOCALAPPDATA "windows-control-mcp"
$env:WINDOWS_CONTROL_HOST = "127.0.0.1"
$env:WINDOWS_CONTROL_SHARED_EVIDENCE = Join-Path $env:WINDOWS_CONTROL_HOME "evidence"
py -3 -m venv "$env:WINDOWS_CONTROL_HOME\venv"
$python = Join-Path $env:WINDOWS_CONTROL_HOME "venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
# Solo la primera vez. El modo 'x' protege un token ya existente.
& $python -c "import os,secrets; from pathlib import Path; (Path(os.environ['WINDOWS_CONTROL_HOME'])/'token.txt').open('x', encoding='utf-8').write(secrets.token_urlsafe(32))"
& $python server.py
```

Por defecto el puerto es `8765` (`WINDOWS_CONTROL_PORT` lo cambia). Usa `http://127.0.0.1:8765/mcp` con el token del archivo. Si el cliente está en otro equipo, abre un túnel hacia ese puerto o selecciona la IP privada del invitado en `WINDOWS_CONTROL_HOST` y permite la conexión solo desde el host autorizado. En el [kit](../mcp-portatil/README.md#conectar-otro-cliente-a-una-vm-existente), `MCP_GUEST_TOKEN_FILE` apunta a una **copia privada en el cliente**. El registro queda en `$env:WINDOWS_CONTROL_HOME\server.log`. Los valores antiguos siguen siendo los predeterminados para instalaciones existentes.

## Ejemplo del despliegue original

Servidor MCP que corre **dentro** de Windows Server 2019, en la sesión interactiva
del usuario `Administrador`. OpenCode (host) se conecta por HTTP y obtiene control
nativo: PowerShell, archivos, servicios, portapapeles, capturas y ratón/teclado.

```
OpenCode host
  └─ MCP remoto  http://192.168.222.134:8765/mcp   (Bearer token)
       └─ pythonw.exe en sesión 1  (tarea "OpenCode Guest MCP")
            ├─ FastMCP + uvicorn en 0.0.0.0:8765
            ├─ pyautogui  → SendInput (ratón/teclado reales)
            ├─ ImageGrab  → captura del escritorio del guest
            └─ PowerShell / subprocess / psutil
```

El servidor del host `vmware-visual-mcp` sigue activo como respaldo (capturas de
la ventana de VMware), pero ya no es necesario para operar el guest.

## Estado actual

| Elemento | Valor |
|---|---|
| Guest | `SEVER-01Eblanco` · `192.168.222.134/24` (DHCP) |
| Usuario / sesión | `SERVIDORES1\Administrador` · sesión 1 |
| Python | 3.13.9 en `C:\Program Files\Python313` |
| Proyecto en el guest | `C:\opencode-agent` |
| Tarea programada | `OpenCode Guest MCP` · Interactive · Highest · AtLogOn |
| Firewall guest | TCP 8765 solo desde `192.168.222.1` |
| Config host | `C:\Users\Enoc\.config\opencode\opencode.json` |
| Capturas | `C:\Users\Enoc\Desktop\iss2` (shared folder `iss2`) |

Archivos en el guest:

- `server.py` — servidor MCP (fuente: `C:\Users\Enoc\windows-control-mcp\server.py`)
- `token.txt` — bearer token (43 caracteres)
- `server.log` — log con rotación a 5 MB al arrancar
- `evidence\` — respaldo local si el shared folder no está montado
- `tmp\` — scripts `.ps1` temporales

## Capturas

`screenshot` y `save_evidence` escriben directamente en la carpeta compartida de
VMware:

- Guest: `\\vmware-host\Shared Folders\iss2`
- Host: `C:\Users\Enoc\Desktop\iss2`

Configuración usada (persiste en el `.vmx`):

```powershell
vmrun -T ws addSharedFolder "<vmx>" iss2 "C:\Users\Enoc\Desktop\iss2"
vmrun -T ws enableSharedFolders "<vmx>"
```

Si el share no está disponible, el servidor guarda en
`C:\opencode-agent\evidence` y sigue funcionando; cuando vuelve el share,
retoma la carpeta del host automáticamente.

## Herramientas

Sistema: `run_powershell`, `run_command`, `get_system_info`, `list_services`,
`read_file`, `write_file`, `list_dir`.

El adaptador portátil activa `compact` para los tres listados. Las llamadas HTTP directas mantienen el detalle completo salvo que se pida `compact: true`.

- `list_dir`: `name_filter` filtra antes de paginar. En modo compacto devuelve nombre y tipo, hasta 60 entradas por defecto. Una página parcial devuelve `items`, `total` y `next_offset`; pasa ese valor como `offset` hasta recibir `null`. `limit: 0` pide todo desde el desplazamiento actual. `compact: false` incluye tamaño y fecha.
- `list_services`: `name_filter` busca en el nombre interno y el visible. El modo compacto devuelve nombre interno y estado.
- `list_windows`: `title_filter` busca en el título. Usa `compact: false` cuando necesites las coordenadas de la ventana.
- `get_system_info`: `quick: true` consulta identidad y pantalla sin medir CPU, memoria, discos ni red.

GUI: `screenshot`, `save_evidence`, `click`, `move_mouse`, `drag`, `scroll`,
`type_text`, `press_keys`, `list_windows`, `focus_window`, `get_clipboard`,
`set_clipboard`.

Las coordenadas de ratón son **absolutas del escritorio del guest** (1164×626
actualmente). `screenshot` devuelve la imagen completa, así que se calculan
directamente sobre ella.

`focus_window` activa la ventana y enfoca el control hijo del centro sin hacer
clic; `type_text` usa el portapapeles automáticamente si hay `ñ`, tildes, etc.

## Operación

Con el venv que tiene `pywinrm`:

```powershell
# Estado de la tarea, health y proceso
C:\Users\Enoc\vmware-visual-mcp\.venv\Scripts\python.exe C:\Users\Enoc\windows-control-mcp\deploy.py --status

# Subir server.py tras un cambio y reiniciar la tarea
C:\Users\Enoc\vmware-visual-mcp\.venv\Scripts\python.exe C:\Users\Enoc\windows-control-mcp\deploy.py
```

Desde OpenCode, sin salir de la conversación:

- `run_powershell` con `Get-Content C:\opencode-agent\server.log -Tail 50`
- health directo: <http://192.168.222.134:8765/health>
- lista de servidores MCP: `opencode.cmd mcp list`

## Seguridad

- El endpoint exige `Authorization: Bearer <token>`; sin token responde 401.
- El firewall del guest solo permite el puerto 8765 desde `192.168.222.1`.
- El token está en `C:\opencode-agent\token.txt` y en `opencode.json`.

Para rotarlo:

1. Generar uno nuevo: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Escribirlo en `C:\opencode-agent\token.txt` (sin salto de línea).
3. Actualizar `headers.Authorization` de `windows-vm` en `opencode.json`.
4. Reiniciar la tarea (`deploy.py --status` no basta; usar `deploy.py` o
   `Stop-ScheduledTask` + `Start-ScheduledTask`).

## Limitaciones y notas

- La **sesión 1 debe estar iniciada y desbloqueada**. Si Windows bloquea la
  sesión, `screenshot` sale negro y `SendInput` no llega a las ventanas.
- La IP es **DHCP**. Si el lease cambia, actualizar `url` en `opencode.json`.
  Opcional: reserva DHCP en VMnet8 o IP estática en el guest.
- No hay autologon configurado: tras reiniciar la VM hay que iniciar sesión para
  que la tarea `AtLogOn` arranque el bridge. Se puede activar autologon si se
  quiere que vuelva solo.
- OpenCode 2.1.4 recarga la config MCP en caliente; si una versión futura no lo
  hace, reiniciar OpenCode y continuar la misma sesión.

## Troubleshooting

| Síntoma | Qué revisar |
|---|---|
| `opencode mcp list` no lo muestra | `url`/`headers` en `opencode.json`, IP del guest |
| 401 | token distinto entre `token.txt` y `opencode.json` |
| Timeout / health falla | tarea parada, puerto 8765, firewall, `server.log` |
| Capturas negras | sesión bloqueada o desconectada |
| La tarea no arranca | `Get-ScheduledTaskInfo` (`267011` = nunca ejecutada, `267009` = ejecutándose) y el log de TaskScheduler |

Evidencia de la prueba inicial: `C:\Users\Enoc\Desktop\iss2\002-notepad-acentos.png`
(Notepad con acentos y ñ escritos desde OpenCode, sin clic manual previo).

## Modo económico y manual de evidencias
- `run_powershell` y `run_command`: `max_chars=4000` por defecto; máximo 30000. Las salidas extensas quedan en `C:\opencode-agent\command-results`; protege esa carpeta, puede contener datos privados. `read_file` lee 12000 bytes por defecto (máximo 200000).
- `screenshot(max_width=0)` conserva tamaño real. Un ancho reducido sirve para inspección, no para calcular clics directos. Las vistas temporales se devuelven en memoria.
- `save_evidence(name, description, session="iis-lab")` guarda PNG completo sin enviarlo al modelo. Usa descripciones de acciones realizadas y resultados comprobados, sin secretos.
- `generate_manual(session="iis-lab", title="Configuración de IIS")` crea MANUAL.md en esa carpeta y devuelve la ruta. Si hubo cambios de carpeta compartida a local, revisa también la carpeta de respaldo; no se fusionan automáticamente.
- El manual documenta capturas, no certifica que el servidor funciona. Verifica servicios y HTTP antes de declarar éxito. Mantén el entorno aislado y las aprobaciones de cambios sensibles.
