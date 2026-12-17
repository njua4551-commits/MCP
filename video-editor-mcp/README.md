# video-editor-mcp

MCP local por stdio para edición reproducible con FFmpeg/ffprobe, Whisper local y exportación MLT para Kdenlive. Todas las rutas de entrada y salida deben estar bajo `VIDEO_EDITOR_ROOT` (por defecto `~/.local/share/opencode/video-workspace`). Las salidas existentes se rechazan para no sobrescribir originales.

Herramientas: `video_workspace`, `video_probe`, `video_cut`, `video_render`, `video_audio`, `video_subtitles`, `video_preview`, `video_transcribe`, `video_export_mlt`.

Ejecutar `npm ci` y luego `npm test`. Configurar en OpenCode con la entrada incluida en `../.opencode/opencode.jsonc`; queda desactivada por defecto y no modifica otros MCP. El MCP no ejecuta comandos arbitrarios: solo invoca los binarios configurados de FFmpeg/ffprobe/Whisper con argumentos construidos y límites de ruta.
