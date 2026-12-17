# Centro de inteligencia · OpenCode V2

Complementos de servidor y terminal para OpenCode 2.5.1. Sin servicio adicional. La interfaz usa `/inteligencia`, la paleta o el panel. En conversación no hacen falta comandos.

- `index.ts` registra `agent_lookup`, `agent_save`, `hermes_send` y los hooks de contexto y reposo. El modelo decide si guarda una preferencia explícita, una decisión duradera o un procedimiento verificado. Respeta las reglas de cada espacio. Los mensajes requieren un destino predeterminado de Hermes. Configurar la acción `hermes_send` con efecto `ask`.
- `bridge.py` crea un agente de Letta Code local al primer guardado. El identificador de modelo en la creación es metadato; no se inicia una conversación de Letta ni se necesita su API. Las sesiones del mismo directorio real comparten notas. En directorios distintos se usan agentes distintos. El índice cubre las notas creadas por el puente, no el historial de chat.
- Las habilidades aprendidas se versionan en MemFS y se publican en `~/.hermes/skills/opencode` con prefijo de proyecto. Hermes independiente las puede ver. El puente filtra las de otros directorios y no sobrescribe las originales. Las plataformas y requisitos de cada habilidad siguen aplicando.
- Al terminar un turno con escrituras se agrupan duplicados exactos y se actualizan los vectores locales. Se recuperan hasta tres recuerdos, limitados a 1800 caracteres en conjunto, como datos en el mensaje del usuario. Los recuerdos recuperados llegan al proveedor de OpenCode. El filtro de secretos es heurístico. Eliminar un elemento no borra el historial Git. Desde Configuración se puede desactivar el recuerdo automático, el aprendizaje, la recuperación o la búsqueda semántica.
- Automatizaciones usa la API de OpenCode para consultar, pausar o reanudar. Creación y delegación se hacen en el chat con las herramientas propias de OpenCode. La mensajería usa `hermes send` con los canales ya configurados.
- «Paneles originales» abre los asistentes oficiales en una ventana independiente de Kitty en el escritorio local. Se usan ejecutables fijos en `~/.local/bin/hermes` y `~/.npm-global/bin/letta`, sin pasar el chat. Se puede cerrar esa ventana o salir del asistente sin cerrar OpenCode. «Mensajería → Configurar Gateway» abre directamente el asistente de canales. La Webapp oficial es opcional: puede iniciar o reiniciar Gateway y la pestaña se cierra independientemente del servicio.

## Entorno local verificado

Hermes 1.0.6 y Letta Code 0.34.103 en PATH. En `~/.local/share/agent-bridge`: `bridge.py`, `venv` de Python 3.12 con `onnxruntime==1.32.0`, `tokenizers==0.22.2`, `PyYAML==6.0.5`; en `model/`, `tokenizer.json` y `model_quantized.onnx` de [Xenova/paraphrase-multilingual-MiniLM-L12-v2](https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/tree/2c4055b12046f11709e9df2c122e59ffbdc2f900) (ONNX en `onnx/` en origen). Sin modelo se usa búsqueda léxica.

Para instalar, copiar los tres archivos TypeScript y `package.json` a `~/.config/opencode/local/agent-bridge/`. Registrar `./local/agent-bridge` en `plugins` tanto del servidor como de la CLI. Estos cambios pueden provocar recarga en vivo. Para desactivar, retirar ambas entradas y el permiso específico. La memoria y las habilidades son independientes de la activación.

Prueba aislada: `~/.local/share/agent-bridge/venv/bin/python test_bridge.py`. Crea un HOME temporal y prueba Letta real sin enviar mensajes ni usar proveedores.
