# Uso eficiente de los MCP
- Activa únicamente los servidores que requiera la tarea. No repitas el inventario ni los esquemas sin necesidad.
- Cisco: pt_apply_batch para tareas de topología; pt_topology_summary para detectar cambios; comprobar IP, IOS y conectividad por separado. pt_capture(save_only=true) guarda PNG sin enviar imagen.
- VMware/Windows: usar PowerShell dentro de la VM autorizada para cambios administrativos. Verificar estado antes y después; evitar acciones destructivas sin aprobación explícita. No modificar el host por error.
- Capturas: save_evidence con una session común después de cada hito relevante; generate_manual al final. Solo solicitar imagen al modelo si requiere interpretación. No registrar credenciales.
- Playwright: usar navegación y consultas enfocadas; evitar capturas y snapshots repetidos. En terminal elegir list-names y call-compact, conservar salida completa localmente y consultar únicamente lo que falta.
- No confundir comando enviado, captura o respuesta parcial con éxito comprobado. Reportar fallos, timeouts, estado desconocido y pruebas pendientes.
