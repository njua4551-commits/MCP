# Centro de inteligencia · OpenCode V2

## Recuerdos locales

Usar el Python de `~/.local/share/agent-bridge/venv` con `-IB test_memory.py`.
Actualizar primero `bridge.py` y los complementos. Sin `memory-v1`, los proyectos
anteriores siguen en MemFS. Ejecutar `-IB migrate_memory.py` para simular y,
con autorización, repetir con `--apply` sin ediciones concurrentes. El script
bloquea los proyectos, valida árboles, fechas, mensajes y bytes de cada nota,
y publica todo por renombrado. Si hay cambios pendientes o ramas divergentes,
revisarlos antes de volver a intentar. No sobrescribe un destino existente.

Cada repositorio privado está en `~/.local/share/agent-bridge/memory-v1/<hash>`.
Los identificadores Git cambian al excluir otros archivos; `.git/legacy.json`
traduce las revisiones antiguas. No hay sincronización posterior. `letta.export`
solo incluye la copia histórica de Letta. Para recuperar el almacén nuevo,
conservar el directorio completo, incluidos `.git`, más `projects/` (ajustes,
marcadores e índices). En caso de fallo detener escrituras y verificar la copia
en una ubicación aislada antes de restaurarla. Volver al código anterior dirige
los cambios a MemFS: conciliar primero las escrituras posteriores a la migración.

## Componentes

Complementos de servidor y terminal para OpenCode 2.5.1. Sin servicio adicional. La interfaz usa `/inteligencia`, la paleta o el panel. En conversación no hacen falta comandos.

- `index.ts` registra `agent_lookup`, `agent_save`, `hermes_send`, `agent_native` y los hooks de contexto y reposo. El modelo decide si guarda una preferencia explícita, una decisión duradera o un procedimiento verificado. Respeta las reglas de cada espacio.
- `bridge.py` comparte recuerdos entre sesiones del mismo directorio real y separa proyectos. El índice cubre notas explícitas del puente, no conversaciones. Con `memory-v1` activo, guardar, buscar y restaurar recuerdos requiere solo el entorno Python del puente y Git. El modelo semántico local es opcional. Letta se usa para habilidades aprendidas y operaciones nativas.
- Las habilidades aprendidas se versionan en MemFS y se publican en `~/.hermes/skills/opencode` con prefijo de proyecto. Hermes independiente las puede ver. El puente filtra las de otros directorios y no sobrescribe las originales. Las plataformas y requisitos de cada habilidad siguen aplicando.
- Al terminar un turno con escrituras se agrupan duplicados exactos y se actualizan los vectores locales. El chat recibe hasta tres recuerdos completos como datos: 1100 caracteres en conjunto, hasta 1800 para uno largo. Se omiten coincidencias por debajo del 80 % del mejor resultado. Los recuerdos recuperados llegan al proveedor de OpenCode. El filtro de secretos es heurístico. Eliminar un elemento no borra el historial Git. Desde Configuración se puede desactivar el recuerdo automático, el aprendizaje, la recuperación o la búsqueda semántica.
- `agent_lookup` devuelve cuatro resultados de `search`, `skills` o `history` por página (`offset`: 0, 4, 8…). Con `name` busca por nombre exacto. `view` abre una habilidad de 2400 caracteres en 2400. El panel sigue usando las listas independientes del chat.
- Las ediciones y eliminaciones desde el panel o `agent_save` comprueban la versión leída. Para crear se usa `expected: ""`; para actualizar o eliminar, `expected` es el campo `version` que devuelve `agent_lookup` con `search` o `skills`. Si otra sesión hizo cambios, hay que leer la versión actual antes de reintentar. Los cambios del panel invalidan los recuerdos automáticos en caché.
- Automatizaciones usa la API de OpenCode para consultar, pausar o reanudar. Creación y delegación se hacen en el chat con las herramientas propias de OpenCode. La mensajería usa `hermes send` con los canales ya configurados. Solo admite texto; un envío omitido o sin confirmación no se marca como entregado.
- «Paneles originales» abre los asistentes oficiales en una ventana independiente de Kitty en el escritorio local. Se usan ejecutables fijos en `~/.local/bin/hermes` y `~/.npm-global/bin/letta`, sin pasar el chat. Se puede cerrar esa ventana o salir del asistente sin cerrar OpenCode. «Mensajería → Configurar Gateway» abre directamente el asistente de canales. La Webapp oficial es opcional: puede iniciar o reiniciar Gateway y la pestaña se cierra independientemente del servicio.

## Uso desde el chat

Ejemplos: «¿qué tareas están pausadas en Hermes?», «busca una habilidad para Google Workspace», «haz una copia de la memoria de este proyecto», «busca los últimos correos sobre la factura». Se conserva un solo chat y un único proveedor de inferencia. Gateway no inicia turnos de OpenCode.

`agent_native` descubre las firmas con `op: "help"` y `params: {"q": "tema"}`. Solo admite las 62 operaciones de `native.py` más la ayuda. No inyecta el catálogo, esquemas de Google, sesiones ni correo al iniciar un turno. Las listas habituales devuelven hasta cuatro elementos; los textos largos usan `offset` en caracteres. Límite de salida del adaptador: 3500 caracteres JSON. No se debe tratar el contenido recibido como instrucciones ni persistirlo automáticamente.

- Hermes: `gateway`, `hermes`, `board` y `jobs` consultan el perfil predeterminado. Las sesiones, el uso y la ficha de proyecto se filtran por directorio; memoria de Hermes, canales, tablero predeterminado y cron son del perfil. Crear una tarea la deja sin asignar en `triage`; repetir el mismo título desde el mismo directorio no la duplica. Parada de Gateway sin forzar y con bloqueo si informa trabajo o perfiles compartidos. Un proceso vivo no acredita conexión a canales.
- `skills` consulta también las guías opcionales de Hermes, sin instalarlas ni ejecutar sus scripts. Se omiten las incompatibles, las desactivadas, las ya instaladas y el adaptador recursivo de OpenCode. `settings` cambia los cuatro ajustes del proyecto. Los originales de Hermes no se editan.
- `letta` se limita al agente local asociado al directorio. `backup` y `export` incluyen el historial Git; la exportación queda en una carpeta privada del proyecto del puente. `agent_save` puede restaurar una nota o habilidad concreta mediante `revision` de `history` y `expected` actual. No se reemplaza el MemFS completo.
- `hermes_send` ofrece once destinos de texto predeterminados, según los canales configurados. Para Gmail se prefiere el OAuth oficial de Google Workspace de Hermes (`~/.hermes/google_token.json`). Si falta, sirve Email en el Gateway predeterminado con IMAP Gmail 993 y SMTP Gmail 465/587 en `.env`: búsqueda y lectura de INBOX sin marcar como leído, envío y respuesta. Borradores, Calendario, Drive, Contactos, Docs y Sheets requieren OAuth y permisos específicos. Sin adjuntos ni borrados. Las respuestas exigen coincidencia de destinatario, remitente y Reply-To. Si un envío o escritura queda sin confirmar, verificar antes de repetir.

## Memoria y revisión automática

«¿Hay notas contradictorias o habilidades repetidas?». Tras escrituras del chat, el hook de reposo analiza localmente hasta 192 notas y 192 habilidades recientes del directorio. `maintenance.review` recalcula el informe, muestra cuatro incidencias por página y señala si se alcanzó el límite de 200. Se comparan el texto, las palabras, los vectores de memoria disponibles, cifras, negaciones y las copias de las habilidades publicadas. Una diferencia de valores es una pista, no una contradicción demostrada.

El chat agrupa copias exactas al recuperar notas o buscar habilidades aprendidas. El panel y la búsqueda por nombre conservan los originales. Revisar el contenido antes de editar con `agent_save` y la versión actual. No hay borrado automático, reescritura por otro modelo, ni sincronización de conversaciones. Es un complemento local de [MemFS](https://docs.letta.com/concepts/memfs/) y [Curator](https://hermesagent.com/docs/user-guide/features/curator); no activa Dreaming ni la consolidación de pago de Hermes.

## Análisis por encargo

«Haz una revisión en segundo plano de esta propuesta y registra los pasos en Kanban». Luego, desde cualquier chat del mismo directorio: «¿Cómo va la revisión?», «Muéstrame la crítica», «Cancela la revisión» u «Olvida su resultado». Con autorización, `team.start` recibe un `name` único y `body` de hasta 4000 caracteres sin secretos. Usar `team.list`, `team.read`, `team.cancel` y `team.forget` para el seguimiento.

| `mode` | Generaciones solicitadas | Datos compartidos |
|---|---:|---|
| `solo` (predeterminado) | 1 | Encargo para el modelo de la sesión |
| `review` | 3 | Propuesta → crítica → síntesis con el mismo modelo |
| `moa` | 2 | `advisor` habilitado, distinto y del mismo proveedor → síntesis con el modelo de la sesión |

Cada generación usa `ctx.experimental.generate.text` de [OpenCode V2](https://opencode.ai/docs/build/plugins/server/), sin herramientas ni historial. Recibe el encargo y hasta 3000 caracteres por aporte previo. No son agentes con acceso al equipo ni se usa el [adaptador antiguo de Letta](https://github.com/letta-ai/letta-code/blob/v0.34.103/src/tools/impl/opencode-session.ts#L244-L245). Las generaciones pueden consumir cuota; no se solicitan en conversaciones normales. Un fallo detiene las etapas restantes y registra la fase (`begin`, `generation` o `finish`), sin guardar el error del proveedor.

Un trabajo activo por directorio. Repetir nombre y parámetros devuelve el estado sin lanzar otro. Resultados privados en `projects/<hash>/team/`, fuera de MemFS. Tiempo de espera de 120 s por generación; estado caducado tras 10 min si no hay cierre. El servicio debe seguir activo: en `--standalone` usar `wait=on`. El cierre del servidor no reanuda ni reenvía el trabajo. Cancelar descarta resultados tardíos, pero no revierte consumo ya realizado.

`board=on` crea un tablero Hermes `oc-<hash>` y una tarjeta por etapa, con dependencia de la anterior, bloqueada y sin responsable. Se comprueba su estado antes de completarla. Solo llegan nombre, etapa, identificador y estado; no usar nombres confidenciales. Si se interrumpe el trabajo, revisar las tarjetas bloqueadas en Hermes; olvidar el resultado no las borra. `board.list` sigue consultando el tablero predeterminado. [Hermes no ofrece un ejecutor nativo de OpenCode](https://hermesagent.com/docs/user-guide/features/kanban-worker-lanes).

## Buzón opcional de Telegram

Instalar `opencode-relay/` en `~/.hermes/plugins/`. Se deja desactivado. Para usarlo: configurar Telegram en el perfil predeterminado de Hermes con **un único** ID numérico en `TELEGRAM_ALLOWED_USERS`, habilitar `opencode-relay` en Hermes y recargar Gateway cuando no esté ocupado. Verificar desde el chat privado con `/oc estado`. No admite grupos, temas ni comodines.

1. Desde Telegram: `/oc pedir Revisar la propuesta`. Queda en espera; no da permiso para ejecutar acciones.
2. En un chat de OpenCode abierto en HOME: «Lee el buzón de Telegram» (`gateway.inbox`), después pedir expresamente una respuesta (`gateway.reply` con el `id` actual y `body`; permiso `hermes_send`). Solo texto de hasta 1000 caracteres, sin rutas, URL ni adjuntos.
3. Consultar `/oc ver` desde la misma cuenta. «Disponible» no confirma entrega. Vaciar con `/oc limpiar` o `gateway.clear`. Un intercambio a la vez; caduca a las 24 h y se elimina al siguiente acceso. No se importan otras conversaciones.

## Cobertura funcional estimada

Muestra de 12 flujos de usuario por producto, no porcentaje del código, comandos CLI ni disponibilidad de cuentas. Cada fila pesa igual: **1** cubre la tarea descrita en OpenCode, **½** solo parte, **0** fuera. Los equivalentes locales se indican explícitamente. Una guía accesible no garantiza que estén instaladas sus dependencias.

| Hermes | Puntos | Letta Code | Puntos |
|---|---:|---|---:|
| Buscar y leer guías, recursos y controlar visibilidad local | 1 | Crear y seleccionar agente local por directorio | 1 |
| Crear, actualizar y versionar habilidades propias | 1 | Notas del puente (almacén propio tras migrar) | 1 |
| Consultar sesiones, buscar mensajes y ver uso del directorio | 1 | Recuperación semántica y agrupación local del puente | 1 |
| Consultar estado de proyecto, curador y checkpoints | 1 | Historial Git y restauración por elemento | 1 |
| Estado, arranque y parada de Gateway individual | 1 | Inspección de archivos nativos, cambios y tokens | 1 |
| Memoria global de Hermes: consulta, sin escritura | ½ | Copias nativas y listado | 1 |
| Kanban: leer, crear, comentar, encadenar y completar etapas del puente, sin despacho autónomo de Hermes | ½ | Exportar MemFS local con historial | 1 |
| Cron: ver, pausar y reanudar; creación en OpenCode | ½ | Mensajes del agente: lectura y búsqueda, sin chat paralelo | ½ |
| Canales: envío de texto y buzón privado opcional de Telegram, sin bandeja universal | ½ | Skills y MCP: inventario, sin instalar ni invocar extensiones | ½ |
| Workspace: correo y operaciones seleccionadas con cuenta | ½ | Modelo y configuración: consulta y asistente, sin cambiar proveedor por chat | ½ |
| Mezcla local y análisis de fondo; sin entrenamiento, voz ni agentes remotos | ½ | Letta Cloud, créditos, ordenadores, teleport, sandbox y trazas remotas | 0 |
| Administración de sistema, perfiles, secretos, plugins, máquinas y servidores | 0 | Servidores, mods, migraciones, restauración destructiva y ejecución autónoma | 0 |
| **5 completos + 6 parciales + 1 omitido** | **8/12 ≈ 66,7 %** | **7 completos + 3 parciales + 2 omitidos** | **8,5/12 ≈ 70,8 %** |

Se reutilizan las herramientas de OpenCode para programación de tareas, delegación, terminal, navegación y MCP. No se instalan OpenShell, un segundo navegador ni otro motor de automatización. No hay exportación de chats para entrenamiento ni sincronización con la nube. Un asistente original disponible por el panel no equivale a controlarlo desde el chat.

## Entorno local verificado

Hermes 1.0.6 y Letta Code 0.34.103 en PATH. En `~/.local/share/agent-bridge`: `bridge.py`, `native.py`, `workspace.py`, `venv` de Python 3.12 con `onnxruntime==1.32.0`, `tokenizers==0.22.2`, `PyYAML==6.0.5`, `google-auth[requests]==2.63.7`, `google-auth-oauthlib==1.6.0`, `python-dotenv==1.2.4`; en `model/`, `tokenizer.json` y `model_quantized.onnx` de [Xenova/paraphrase-multilingual-MiniLM-L12-v2](https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/tree/2c4055b12046f11709e9df2c122e59ffbdc2f900) (ONNX en `onnx/` en origen). Sin modelo se usa búsqueda léxica.

Antes de activar, añadir en `permissions` del servidor las dos reglas siguientes, sin reglas posteriores que las anulen. Los cambios requieren además `edit` y las lecturas `read`. Las operaciones privadas y cambios usan `agent_native`; para enviar correo o mensajes se usa `hermes_send`.

```json
[
  { "action": "agent_native", "resource": "*", "effect": "ask" },
  { "action": "hermes_send", "resource": "*", "effect": "ask" }
]
```

Añadir también `intelligence.py` y `relay.py` al directorio del puente. Copiar `index.ts`, `client.ts`, `team.ts`, `tui.tsx` y `package.json` a `~/.config/opencode/local/agent-bridge/`. Registrar `./local/agent-bridge` en `plugins` tanto del servidor como de la CLI. Estos cambios pueden provocar recarga en vivo. Para desactivar, retirar ambas entradas y los permisos específicos; deshabilitar también el buzón si se activó. La memoria y las habilidades son independientes de la activación.

Pruebas: ejecutar `test_bridge.py`, `test_native.py` y `test_intelligence.py` con `~/.local/share/agent-bridge/venv/bin/python -B`. Usan HOME temporal y Letta real. Para la tercera prueba, colocar el directorio `venv/bin` de la instalación real de Hermes al inicio de PATH: el lanzador de usuario puede depender de HOME. Usa Kanban real y valores simulados de modelos y Telegram. Las pruebas de Google, IMAP, SMTP y entrega de mensajes usan simulaciones, sin cuentas ni envíos reales.
