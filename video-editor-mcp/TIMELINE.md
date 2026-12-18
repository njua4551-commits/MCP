# Timeline MLT gestionado (P1)

Esta entrega produce **`.mlt` gestionado**, no `.kdenlive`: se comprueba la
serialización MLT reconstruible y `melt`, no la compatibilidad específica de
la interfaz de Kdenlive.

`timeline.py` recibe un JSON por stdin y escribe solo JSON por stdout. El
proyecto tiene exactamente tres pistas: `base`, `overlay`, `audio`.

```json
{"root":"/workspace","tool":"video_project_build","args":{
  "output":"/workspace/demo.mlt","dry_run":true,
  "manifest":{"profile":{"width":1080,"height":1920,"fps_num":24,"fps_den":1},
    "tracks":["base","overlay","audio"],
    "clips":[
      {"id":"base","input":"/workspace/base.mp4","track":0,"start":0,"end":1440,
       "source_in":0,"source_out":1440},
      {"id":"overlay","input":"/workspace/overlay.mp4","track":1,"start":0,"end":1440,
       "source_in":0,"source_out":1440,
       "keyframes":[{"frame":0,"x":0,"y":0,"scale":0.5,"opacity":0.8},
                    {"frame":1439,"x":0.5,"y":0.2,"scale":1,"opacity":0.8}]},
      {"id":"audio","input":"/workspace/audio.mp4","track":2,"start":0,"end":1440,
       "source_in":0,"source_out":1440,"gain_db":-3}]}},
  "ffprobe":"ffprobe","ffmpeg":"ffmpeg",
  "mlt_prefix":"/home/user/.local/opt/ea-mlt-26.12/usr"}
```

## Contrato de render de 60 s

Para 60 s verticales a 24 fps: perfil `1080x1920`, tres pistas y
`duration_frames: 1440`; render completo con `start:0,end:1440`. La salida
temporal se verifica con `ffprobe`: 1440 cuadros, resolución/fps del perfil,
audio a 48 kHz, H.264/AAC, `yuv420p` y `faststart`. El tiempo máximo viene de
`VIDEO_JOB_TIMEOUT` (por defecto 600 s).

El ejemplo reproducible sintético opcional está en
`test_timeline.py`; usa una fixture azul ficticia y un tono de 48 kHz. No se
ejecuta un master 1080x1920 de 60 s por defecto para evitar duplicar renders;
el contrato anterior es el caso de prueba del cliente.

## Seguridad y comprobaciones

- `ffprobe` valida obligatoriamente cada fuente real local: stream, duración,
  fps, rango de fuente y compatibilidad con el perfil. No se usa el fps de
  una playlist para validar.
- `source_in/source_out` son cuadros de fuente; la duración debe coincidir
  con `[start,end)`. No hay superposición dentro de una pista.
- `base` y `overlay` ocultan audio; `audio` oculta vídeo. Se genera transición
  `qtblend` entre base/overlay; el audio se mezcla por la tercera pista y su
  ganancia se aplica en dB.
- `x`, `y`, `scale` y `opacity` se convierten a `transition.geometry` del
  filtro real `affine`. El render devuelve evidencia numérica
  `visual_verification.first_last_mean_abs` cuando hay keyframes.
- `video_project_validate` reconstruye desde el manifiesto y ejecuta `melt`
  solo sobre esa reconstrucción con `in=0 out=1`.
- Todas las rutas están confinadas a `root`, sin symlinks. Se escribe a
  temporales y se publica con `os.link`; nunca se sobrescribe.
- `dry_run` es verdadero por defecto tanto al construir como al renderizar.

Los nombres `base.mp4`, `overlay.mp4`, `audio.mp4` y las fixtures son
ficticios.
