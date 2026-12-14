# Cisco Packet Tracer MCP

Para instalar la versión probada con Packet Tracer 9.0.1, sigue la [guía del kit portátil](../mcp-portatil/cisco/README.md). Incluye el módulo `.pts` listo para importar, ejemplos `.pkt` y una prueba de conectividad.

Esta carpeta conserva la versión TypeScript independiente y sus [instrucciones originales](INSTALAR.md).

## Operaciones compactas
- `pt_run_show` inicia la consola cuando IOS pide pulsar Intro y avanza `--More--` sin cambiar la configuración. Tanto aquí como en `pt_ping`, `finished: false` indica salida parcial. Comprueba el contenido incluso si terminó.
- `pt_get_network`: `view: "devices"` solo lista dispositivos; `"topology"` añade conexiones; `"full"` incluye también todos los puertos. `device: "SW1"` filtra por nombre exacto y enlaces de ese dispositivo. Si falta el propietario de algún extremo, el puente consulta los puertos para resolverlo. Por defecto se usa `full`, o `topology` con `PT_MCP_NETWORK_VIEW=topology`.
- `pt_apply_batch`: hasta 40 operaciones ordenadas en un solo script de Packet Tracer; evita duplicar dispositivos y cables compatibles, verifica topología y devuelve avance parcial. IP enviada requiere validación aparte. `dry_run: true` únicamente lee el inventario y valida la forma de entrada; no ejecuta ni simula.
- `pt_topology_summary`: cantidades y revisión SHA-256 del inventario visible. Envía `known_revision` para comparar. No incluye configuración IP/IOS ni enlaces no expuestos.
- Si falla un lote, inspecciona la topología antes de repetir. No hay rollback automático.
- Las herramientas anteriores se conservan. El kit portátil mantiene Wi-Fi y captura del lienzo.

Ejemplo de argumentos del lote:
```json
{"steps":[{"kind":"device","name":"SW1","model":"2960-24TT"},{"kind":"device","name":"PC1","model":"PC-PT","x":250,"y":250},{"kind":"link","device1":"PC1","interface1":"FastEthernet0","device2":"SW1","interface2":"FastEthernet0/1","cable":"straight"},{"kind":"pc","device":"PC1","ip":"192.168.1.10","mask":"255.255.255.0"}]}
```
