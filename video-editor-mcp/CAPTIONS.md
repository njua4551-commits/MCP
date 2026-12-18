# Transcripción y subtítulos

`captions.py` recibe un único JSON por stdin:

```json
{"root":"/workspace","tool":"video_captions","args":{
  "input":"/workspace/words.json","output":"/workspace/captions.ass",
  "style":"sobrio","platform":"youtube"
}}
```

Las rutas deben ser absolutas, estar bajo `root`, no contener enlaces simbólicos
y la salida no puede existir. Los errores operativos producen JSON con `ok:false`
y código de salida 1; stdout nunca contiene trazas ni mensajes de FFmpeg.
Las escrituras aceptan `dry_run:true` (por defecto se conserva el comportamiento
anterior, `false`) y entonces solo validan y devuelven el plan. El límite de cada
proceso es `VIDEO_JOB_TIMEOUT` en segundos (600 por defecto, máximo 3600).

## Herramientas

- `video_transcribe`: convierte audio con el `ffmpeg` configurado y ejecuta
  `whisper-cli` local con el modelo indicado por `model`. Produce JSON con
  `words`, `start`, `end`, idioma y duración. Acepta `language`, `model`
  (`small` requiere `ggml-small.bin` junto al modelo base), `word_timestamps` y hasta 100
  `terms` esperados. No descarga modelos. Usa los intervalos en milisegundos de
  Whisper (`-ojf -ml 1 -sow`); son estimaciones que requieren revisión.
- `video_captions`: lee ese JSON (o una lista de palabras equivalente) y crea
  `.srt` o `.ass`. `sobrio` agrupa palabras en cues legibles; `palabra-a-palabra`
  genera un cue por palabra. ASS aplica márgenes de zona segura distintos para
  `generic`, `youtube`, `tiktok` y `reels`.
- Con `preview:true` y `preview_output:"/workspace/preview.png"` genera además
  una imagen 1080×1920 con la primera línea, zona segura general y zona inferior
  de riesgo. La imagen también respeta no sobrescritura y `dry_run`.

FFmpeg y ffprobe reciben `-protocol_whitelist file` y una lista explícita de
formatos permitidos; no se aceptan playlists ni protocolos remotos.

Si no se solicita preview, la respuesta incluye `preview:null`. Comprobar
sincronía en cinco puntos y revisar el resultado final en el reproductor.
Pruebas: `python3 -m pytest -q test_captions.py`.
