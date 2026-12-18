# Calidad multimedia

`quality.py` es un proceso de una sola ejecución:

```sh
printf '%s' '{"root":"/ruta/workspace","tool":"video_probe","args":{"input":"/ruta/workspace/a.mp4"},"ffmpeg":"ffmpeg","ffprobe":"ffprobe"}' | python3 quality.py
```

La salida estándar es un único JSON (`ok:false` y código 1 ante error operativo).
Todas las entradas y salidas deben ser rutas absolutas canónicas bajo `root`; no se
siguen enlaces simbólicos y nunca se sobreescribe una salida existente. Los medios
son locales y se limita el tamaño de respuestas y listas. Las lecturas FFmpeg usan
`-protocol_whitelist file` y una lista de demuxers de medios (sin playlists).
Las escrituras tienen `dry_run:true` por defecto; solo se materializan con
`dry_run:false`, con extensiones de salida restringidas. El límite de cada trabajo
es `VIDEO_JOB_TIMEOUT` segundos.

Implementa `video_probe`, `video_qc`, `video_loudness`, `video_frames`,
`video_rhythm`, `video_compare`, `video_silence`, `video_scenes`, `video_proxy` y
`video_normalize_media`. Silencios y escenas son propuestas, no ediciones.
`video_frames` acepta `times` o un `interval` y crea una hoja de contactos real.
Los proxies guardan una huella lateral y se reutilizan si coincide el SHA-256 del
original y la configuración. Normalización/proxy fuerzan CFR cuando corresponde,
audio a 48 kHz y `faststart`, conservando el original.
`video_probe` conserva `input` y `metadata` de ffprobe y agrega fps exacto/VFR,
orientación, color, SAR, duración y avisos. El servidor ejecuta `video_qc` con
`qc.py`; revisa la posición de los átomos MP4 y decodifica el archivo completo.

Los ejemplos y pruebas deben usar medios sintéticos; no incluir rutas privadas ni
material del cliente.
