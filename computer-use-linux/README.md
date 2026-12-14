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

Repite el comando para ocultar la vista. Es una miniatura local sin teclado
ni ratón: los clics pasan a la ventana de abajo. No se envían imágenes al modelo.

## Uso del MCP

Consulta `workspace_list` antes de crear otro espacio. En `workspace_start` pasa
`id`, `purpose` y `acknowledge_hidden_workspace: true`. El adaptador fuerza X11
y desactiva el visor automático. Reutiliza el mismo `id` en `workspace_launch_app`
con `command` como lista y `wait_window: true`. Al terminar usa `workspace_stop`
solo para espacios propios que ya no necesites.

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
