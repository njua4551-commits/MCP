# video-editor-mcp

MCP local por stdio para edición reproducible con FFmpeg/ffprobe, Whisper local y exportación MLT para Kdenlive. Todas las rutas de entrada y salida deben estar bajo `VIDEO_EDITOR_ROOT` (por defecto `~/.local/share/opencode/video-workspace`). Las salidas existentes se rechazan para no sobrescribir originales.

Medios: `video_workspace`, `video_probe`, `video_cut`, `video_render`, `video_audio`, `video_subtitles`, `video_preview`, `video_transcribe`, `video_export_mlt`.

## Cola y calidad (0.3)

Desde 0.3.1 `video_qc` y `qc_profile` admiten `expected_frames` y `expected_channels` opcionales. Ejemplo: `{"width":1920,"height":1080,"fps":30,"expected_frames":1920,"expected_channels":2}`. Usá una ruta absoluta dentro de la raíz. El conteo se realiza durante la decodificación completa sin duplicar cuadros. Se comprueba el primer audio. Revisá `pass` y cada valor incluso si `ok` es verdadero.

Node 22+, Python 3.10+, FFmpeg y ffprobe. En Linux se necesita `flock`. `npm ci`, `npm test` y `python3 -m pytest -q` desde esta carpeta. Usar medios locales de confianza; la raíz no sustituye a un sandbox.

`background:true` devuelve `job_id` en operaciones largas. Sin él se espera el resultado. `video_job_status`, `video_job_cancel` y `video_job_list` administran los últimos 64 trabajos de la conexión. Cerrar la conexión cancela el trabajo pendiente. No se ejecuta un servicio permanente. En Linux las conexiones con la misma raíz comparten exclusión; cada conexión ordena sus pendientes por render, transcripción, proxy y resto. No coordina programas externos. Con `estimate_s` el progreso es una estimación de tiempo. `timeout_s` por trabajo: 1200 por defecto, hasta 7200. `reserve_mb` mínimo libre para render, transcripción o proxy en segundo plano: 1024 por defecto. Si el equipo informa fuentes de alimentación desconectadas se rechazan esas tareas. Revisar batería, temperatura y espacio antes de iniciar.

Los trabajos de escritura registran eventos y huella de la petición en `.video-jobs/` sin guardar texto ni contenido de medios. `dry_run:true` en las operaciones heredadas de conversión solo verifica rutas. Un proceso interrumpido puede dejar temporales, especialmente en herramientas antiguas: comprobar salidas antes de reutilizarlas.

`video_qc` comprueba MP4 H.264, yuv420p, SAR 1:1, AAC 48 kHz, orden moov/mdat, decodificación con `-xerror`, negro ≥0.3 s, congelado ≥1.5 s, LUFS y pico real. Perfil predeterminado 1080×1920, −16 ±1 LUFS, pico ≤−1 dBTP. FPS solo si se solicita. Las alertas pueden corresponder a decisiones creativas. `ok` indica ejecución y `pass` el resultado técnico. En renders, `qc_profile:{width,height,fps,target_lufs}` añade al resultado la comprobación de la salida. La publicación requiere revisión independiente.

`video_stabilize`: MP4, `input`, `output`, `smoothing` y `dry_run` (predeterminado true). Requiere vidstab. Comparar el recorte y evitar movimientos artificiales. Ver [medios](QUALITY.md), [subtítulos](CAPTIONS.md) y [tres pistas](TIMELINE.md).

## Proyectos de una pista

Requiere Python 3.10+ y, para render de montaje, `melt` 7 con avformat, brightness y volume en PATH o `VIDEO_EDITOR_MLT_PREFIX` apuntando al prefijo con `bin/melt`, `lib/mlt-7` y `share/mlt-7`. `TEST_MELT=1 npm test` fuerza las pruebas de render. Solo archivos locales de confianza y carpetas existentes. No abrir proyectos ajenos sin revisar sus medios.

1. `video_project_inspect`: `input` absoluto `.mlt` o `.kdenlive`, `offset` y `limit` opcionales. Devuelve revisión SHA-256, perfil, pistas XML y entradas paginadas. `managed:false` permite inspección y copia, no ejecución ni cambios. Los MLT simples de `video_export_mlt` tampoco son gestionados.
2. `video_project_patch`: crear una secuencia con `{"output":"/ruta/v1.mlt","edits":[{"op":"insert","id":"a","at":0,"input":"/ruta/a.mp4","start":0,"end":48}]}`. Primero simulación, después repetir con `dry_run:false`. Para editar, añadir `input` de la versión anterior, su `expected_revision` y un `output` nuevo. Validación del lote en memoria y publicación mediante enlace exclusivo; el original se mantiene. Repetir un lote idéntico reutiliza su salida. Cada MLT conserva la revisión padre, IDs, cortes y metadatos de fuente. Una modificación de tamaño, fecha o inodo requiere reconstruir o recuperar el medio.
3. `video_project_render`: `input`, `expected_revision`, `output` MP4 y opcionalmente `start`, `end` del montaje. Verifica perfil y cantidad de cuadros. Comprobar visualmente y escuchar antes de entregar.
4. `video_project_snapshot`: `input`, `expected_revision`, `output` nuevo en la misma carpeta y extensión. Para recuperar, copiar la última versión válida con otro nombre. Los recursos externos no se copian.

Una pista continua, clips con el mismo tamaño y fps, progresivos de píxel cuadrado y cadencia constante. Rangos `[start,end)` en cuadros de fuente para `insert`, `trim` y `replace`. `move` e `insert` usan `at` como índice final desde cero. `split` usa `at` relativo al clip y `new_id`; quitar primero el fundido. `delete` cierra el hueco. `gain` en `db`, `fade` visual de entrada y salida en `frames`, `marker` con `label` del clip en metadatos MCP. Estos cambios se identifican por `id`. Para varias pistas, transiciones superpuestas, efectos libres o un archivo guardado de nuevo por Kdenlive, usar el editor nativo sobre una copia.

Ejecutar `npm ci` y luego `npm test`. Configurar en OpenCode con la entrada incluida en `../.opencode/opencode.jsonc`; queda desactivada por defecto y no modifica otros MCP. El MCP no ejecuta comandos arbitrarios: solo invoca los binarios configurados de FFmpeg/ffprobe/Whisper con argumentos construidos y límites de ruta.
