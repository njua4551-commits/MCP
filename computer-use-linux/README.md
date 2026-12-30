# Escritorios privados en Linux

| Petición | Servidor | Dónde trabaja |
| --- | --- | --- |
| «Abre Dolphin en el espacio virtual `trabajo`» | `linux-virtual` | Escritorio X11 con foco, teclado, ratón y portapapeles propios. |
| «Navega con Firefox» | `playwright` | Pantalla privada de Firefox con perfil persistente. |
| «Usa la ventana que ya abrí en el workspace 3 de Hyprland» | `linux-real` | Sesión real, con el puntero y el foco del usuario. Activar solo para ese caso. |

Los espacios virtuales tienen nombre propio, independiente de la numeración de
Hyprland. Ejecutan las aplicaciones instaladas con los archivos y permisos del
usuario. Para programas que reutilizan una instancia, usa un perfil independiente
o una instancia nueva y confirma que la ventana aparece en el espacio virtual.

## Consultas breves en Linux

El adaptador `mcp-portatil/workspace.py` usa `--real` para el escritorio visible
y sin argumentos para el virtual. Requiere Python 3. El ejecutable nativo directo
conserva sus respuestas originales.

- `list_windows` y `workspace_list_windows` resumen ventanas. Usa `full_detail: true`
  para coordenadas y procesos. Envía la `revision` anterior como `if_unchanged`
  con las mismas opciones para omitir filas idénticas. Se consulta siempre el
  estado actual; la revisión breve no detecta cambios internos de la ventana.
- En `linux-real`, `get_app_state` usa `tree_detail: "minimal"` sin imagen por
  defecto, también en `run_batch`. Pide `include_screenshot: true` o `tree_detail:
  "full"` cuando haga falta.
  Para repetir `get_app_state` con el mismo filtro, pasa la `revision` recibida
  como `if_unchanged`. Si devuelve `unchanged: true`, conserva el árbol anterior
  y usa el **nuevo** `snapshot_id`. Solo compara el estado accesible devuelto,
  no píxeles. Sin revisión en árboles parciales, sin alcance o con errores.
  Cambiar de sesión o reiniciar el adaptador obliga a leer el estado completo.
- `run_batch` y `workspace_batch` aceptan `verify_title` opcional. Añade una
  consulta final sin repetir acciones (reserva un paso). En el real comprueba
  inmediatamente una subcadena exacta; el virtual espera hasta 1,5 s. Verifica
  `ok` y `title_found: true`. Un título ya abierto también coincide: esto solo
  confirma su presencia, nunca que un guardado o envío haya tenido éxito.

## Lotes con comprobaciones opcionales

- `linux-real` en Hyprland: usa `run_batch` con `guard_window_id` obtenido
  de la ventana enfocada. Ejemplo de lectura:
  `{"guard_window_id":123,"steps":[{"tool":"focused_window"}],"check_titles":["Editor"]}`.
  Comprueba foco y ventanas visibles antes y después de cada acción. Detiene
  los pasos restantes si cambia el foco, aparece otra ventana visible, cambia
  el puntero entre pasos, se cancela la solicitud o no puede verificar el estado.
  Usa hasta 30 pasos en la misma ventana: `focused_window`, `get_app_state`,
  `click`, `press_key`, `type_text`, `set_value`, `perform_action`, `scroll` o
  `drag`. Para abrir diálogos intencionalmente termina el lote y revisa el nuevo estado.
  Dos lotes protegidos del mismo directorio de ejecución de usuario no se
  intercalan: el segundo falla sin actuar. Tras un timeout se espera la respuesta
  pendiente antes de desbloquear. No cubre acciones sueltas ni lotes sin guarda.
- Para verificar el estado final añade al lote protegido, por ejemplo,
  `"expect_element":{"role":"label","name":"Listo"}`. Comprueba presencia
  única y exacta en el árbol accesible de la ventana (hasta seis lecturas,
  dos segundos para iniciar sondeos, más la latencia nativa). No repite la
  acción. Puede coincidir un elemento preexistente. Si falla la verificación,
  revisa `completed_steps` y el estado actual antes de decidir; no reenvíes.
  Cada lectura reemplaza el snapshot anterior. Vuelve a consultar tras cambios.
- En ambos escritorios `check_titles` es una lista con una subcadena por paso
  (vacía para omitir). Sustituye `verify_title`, exige detenerse en errores y
  en el real requiere `guard_window_id`. Espera hasta 1,5 s por título sin
  repetir la acción. En virtual inserta `wait_window` en el lote y sus resultados
  (máximo 100 pasos contando esperas); puede coincidir cualquier ventana del
  escritorio privado. En el real comprueba la ventana fijada y devuelve
  `verified` por paso. No demuestra que el contenido haya cambiado.
- La protección es por muestreo: no intercepta el teclado ni detecta todos
  los movimientos durante clics, diálogos internos o cambios entre lecturas.
  Una acción ya enviada puede terminar. Si `effect_unknown` es verdadero,
  revisa el efecto antes de reintentar. No sustituye la autorización del usuario.
  Sin estos parámetros se conserva la ejecución nativa de lotes.

## Audio del escritorio virtual

Instala `pactl` y usa PulseAudio o PipeWire con `pipewire-pulse`. Al iniciar
una aplicación con `launch_app` o `batch` (`launch`), el adaptador Linux
reutiliza o crea la salida nula `linux_virtual`. No cambia la salida predeterminada.
La salida se comparte entre sesiones y permanece hasta reiniciar el servicio
de audio. No grabes su monitor para analizar contenido privado; usa el archivo
autorizado directamente. Sin una salida verificada se bloquea la conexión de audio
normal de la aplicación. No se expone el socket nativo de PipeWire al escritorio.

Esto dirige clientes que respetan el entorno, no aísla ALSA directo, aplicaciones
que eligen otro dispositivo ni instancias ya abiertas. No afecta a `linux-real`
ni al lanzador independiente de Playwright. Reconecta el MCP tras actualizarlo
cuando terminen los trabajos activos.

## Preparación

1. Instala Python 3, Xvfb, Xauth, Openbox, `xdpyinfo`, `xwininfo`, `xset`,
   `xdotool`, `xclip`, D-Bus y AT-SPI. `x11.py` también admite un prefijo
   local en `~/.local/opt/mcp-x11/usr` con `bin`, `lib` y `share`.
2. Para Linux virtual, instala [agent-workspace-linux 0.8.0](https://github.com/agent-sh/agent-workspace-linux/releases/tag/v0.8.0)
   en `~/.local/bin` o en el `PATH`. Para Firefox, sigue las
   [instrucciones del lanzador](../playwright-mcp/README.md#firefox-en-segundo-plano).
3. Copia las entradas que necesites de [opencode.json.example](opencode.json.example)
   a `mcp.servers`, ajusta las rutas absolutas y conéctalas desde `/mcps`.
   `linux-real` usa el [controlador de la sesión real](../README.md#control-de-la-sesión-real).

## Ver sin interrumpir

En Wayland con layer-shell se necesitan GTK 4, gtk4-layer-shell, PyGObject,
Pycairo y python-xlib. Desde esta carpeta, crea el acceso con
`ln -s "$PWD/mcp-ver" ~/.local/bin/mcp-ver` si `~/.local/bin` está en el `PATH`.

- `mcp-ver`: muestra el Firefox de Playwright mientras está abierto.
- `mcp-ver trabajo`: muestra el escritorio virtual llamado `trabajo`.
  Si hay varios activos con ese nombre, usa `mcp-ver` con el `status.id`
  completo que devolvió `workspace_start`.

Repite el comando para ocultar la vista. Es una miniatura local sin teclado
ni ratón: los clics pasan a la ventana de abajo. No se envían imágenes al modelo.
Con XDamage el visor agrupa los cambios y evita recapturar una imagen estática.
Si no está disponible, mantiene el refresco periódico de 250 ms.

## Uso del MCP

En `workspace_start` pasa `purpose` y `acknowledge_hidden_workspace: true`.
Omite `id` en todas las llamadas para usar el escritorio de la sesión. Para
trabajar con varios, indica un alias corto y repítelo en las llamadas a ese
espacio. `workspace_launch_app` recibe `command` como lista y `wait_window: true`.
Usa `workspace_stop` al terminar. El visor X11 es opcional.

En Linux, los escritorios nuevos se apagan tras 10 minutos **vacíos** mediante
el temporizador de `agent-workspace-linux` 0.8.0. Pausar una sesión no cierra
ventanas, aplicaciones ni trabajos en segundo plano. Para ajustar el plazo
define `AGENT_WORKSPACE_EMPTY_TIMEOUT_SECONDS` en el entorno del MCP (`1800`
restaura el valor original; `0` desactiva el apagado automático). Prueba local
con X11 y python-xlib: `python3 test_idle.py`.

El adaptador deriva el ID desde `_meta["ai.opencode/sessionID"]`, sin una consulta
previa ni registros de reservas. Dos sesiones pueden usar el mismo alias aunque
compartan servidor MCP. `workspace_list` solo devuelve los espacios de la sesión
y las operaciones rechazan IDs completos ajenos. Reconectar la misma sesión de
OpenCode conserva los nombres. En clientes sin esos metadatos el alcance es la
conexión stdio. Los archivos y perfiles de aplicaciones siguen siendo del usuario.

Si actualizas con sesiones en curso, termina sus espacios antiguos antes de
reconectar el MCP en esa ubicación. Para probar el aislamiento en Linux con las
dependencias instaladas, ejecuta `python3 test_isolation.py` desde esta carpeta.

Prefiere `workspace_ui_find`, `workspace_ui_read` y `workspace_ui_set_value`.
Si no exponen un control, usa `workspace_screenshot_window`, abre el PNG de
`screenshot.path` y usa las coordenadas de la imagen en `workspace_click_window`.
Para menús que salen de la ventana, `workspace_screenshot` captura todo el
escritorio virtual. No hace falta activar `mcp-ver` ni `linux-real`.

Para texto con espacios, saltos, caracteres no ASCII o más de 80 caracteres,
el adaptador usa el pegado privado en lugar de simular cada tecla. El límite
del pegado es 64 KiB. En terminales usa `workspace_paste_window` con
`key: "ctrl+shift+v"`. Comprueba lo escrito antes de reintentarlo.
`workspace_batch` omite la captura final salvo petición explícita.
