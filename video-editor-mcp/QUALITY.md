# Calidad multimedia

## Revisión sincronizada (0.4.0)

`video_review_av` es de lectura. Recibe `input` y `report` absolutos dentro de la raíz, `start`/`end` opcionales en segundos [inicio, fin) y hasta 24 `marks`. Requiere un informe local de confianza en JSON de hasta 32 MiB. Ejemplo mínimo de esquema (reemplazar el hash):

```json
{"local":true,"archivo":"SHA256","video":{"inicio":0,"fin":1,"n":1,"cuadros":[[0]],"escenas":[[0,1]],"alertas":[],"visuales":[[0,1]]},"audio":{"ataques":[[0.12,1]],"rms":[[0,-25]],"silencios":[],"lufs":-16,"tp":-2}}
```

`cuadros` comienza con PTS en segundos, `visuales` y `ataques` son pares tiempo/fuerza. `alertas` usa tipo, tiempo y opcionalmente fin o valor. Solo usar con tiempos relativos al inicio de reproducción. La huella vincula el medio; el informe debe provenir de un analizador fiable. `report_audio` es global al informe; el rango RMS es del intervalo. `pairs` indica ataque más próximo menos instante visual en ms (ventana ±450 ms, incluso fuera del tramo); varios candidatos son ambiguos. Sin marcas se muestrean hasta 12 eventos y 8 imágenes de contexto. Sin coincidencia devuelve `null`. No certifica sincronía ni calidad perceptiva.

`node review.mjs clip.mp4 informe.json carpeta-nueva 1.2 2.5` inicia un cliente MCP local con raíz temporal propia, usa `video_review_av` y `video_frames` y retira las copias. `review.json` enlaza cada celda de `frames.png` con tiempo solicitado, cuadro estimado y RMS cercano, por filas de hasta cuatro. La búsqueda de FFmpeg puede variar con VFR o marcas no normalizadas; confirmar los casos dudosos con PTS y decodificación lineal. No sobrescribe la carpeta.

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
