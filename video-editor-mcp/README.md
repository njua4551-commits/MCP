# video-editor-mcp

MCP local por stdio para edición reproducible con FFmpeg/ffprobe, Whisper local y exportación MLT para Kdenlive. Todas las rutas de entrada y salida deben estar bajo `VIDEO_EDITOR_ROOT` (por defecto `~/.local/share/opencode/video-workspace`). Las salidas existentes se rechazan para no sobrescribir originales.

Medios: `video_workspace`, `video_probe`, `video_cut`, `video_render`, `video_audio`, `video_subtitles`, `video_preview`, `video_transcribe`, `video_export_mlt`.

## Proyectos (0.2)

Requiere Python 3.10+ y, para render de montaje, `melt` 7 con avformat, brightness y volume en PATH o `VIDEO_EDITOR_MLT_PREFIX` apuntando al prefijo con `bin/melt`, `lib/mlt-7` y `share/mlt-7`. `TEST_MELT=1 npm test` fuerza las pruebas de render. Solo archivos locales de confianza y carpetas existentes. No abrir proyectos ajenos sin revisar sus medios.

1. `video_project_inspect`: `input` absoluto `.mlt` o `.kdenlive`, `offset` y `limit` opcionales. Devuelve revisión SHA-256, perfil, pistas XML y entradas paginadas. `managed:false` permite inspección y copia, no ejecución ni cambios. Los MLT simples de `video_export_mlt` tampoco son gestionados.
2. `video_project_patch`: crear una secuencia con `{"output":"/ruta/v1.mlt","edits":[{"op":"insert","id":"a","at":0,"input":"/ruta/a.mp4","start":0,"end":48}]}`. Primero simulación, después repetir con `dry_run:false`. Para editar, añadir `input` de la versión anterior, su `expected_revision` y un `output` nuevo. Validación del lote en memoria y publicación mediante enlace exclusivo; el original se mantiene. Repetir un lote idéntico reutiliza su salida. Cada MLT conserva la revisión padre, IDs, cortes y metadatos de fuente. Una modificación de tamaño, fecha o inodo requiere reconstruir o recuperar el medio.
3. `video_project_render`: `input`, `expected_revision`, `output` MP4 y opcionalmente `start`, `end` del montaje. Render de hasta 150 s de cómputo, con verificación de perfil y cantidad de cuadros. Para trabajos pesados exportar desde el editor. Comprobar visualmente y escuchar antes de entregar.
4. `video_project_snapshot`: `input`, `expected_revision`, `output` nuevo en la misma carpeta y extensión. Para recuperar, copiar la última versión válida con otro nombre. Los recursos externos no se copian.

Una pista continua, clips con el mismo tamaño y fps, progresivos de píxel cuadrado y cadencia constante. Rangos `[start,end)` en cuadros de fuente para `insert`, `trim` y `replace`. `move` e `insert` usan `at` como índice final desde cero. `split` usa `at` relativo al clip y `new_id`; quitar primero el fundido. `delete` cierra el hueco. `gain` en `db`, `fade` visual de entrada y salida en `frames`, `marker` con `label` del clip en metadatos MCP. Estos cambios se identifican por `id`. Para varias pistas, transiciones superpuestas, efectos libres o un archivo guardado de nuevo por Kdenlive, usar el editor nativo sobre una copia.

Ejecutar `npm ci` y luego `npm test`. Configurar en OpenCode con la entrada incluida en `../.opencode/opencode.jsonc`; queda desactivada por defecto y no modifica otros MCP. El MCP no ejecuta comandos arbitrarios: solo invoca los binarios configurados de FFmpeg/ffprobe/Whisper con argumentos construidos y límites de ruta.
