# Reglas Cisco Packet Tracer
- Opera solo en laboratorios autorizados; guarda copia del .pkt antes de cambios.
- Comprueba pt_status al iniciar o tras fallos. Lee pt_docs solo cuando necesites API nueva.
- Usa pt_apply_batch (dispositivos, cables, IP; hasta 40 pasos) y pt_topology_summary para evitar llamadas e inventarios repetidos.
- Un fallo o timeout puede dejar cambios parciales. Inspecciona antes de reintentar. Los existentes compatibles se omiten.
- IP sent_unverified exige verificación adicional. Comprueba conectividad con salida concluyente de pt_ping y configuración con pt_run_show. No supongas éxito por finished=true.
- Captura solo hitos o excepciones; no repitas imágenes. No inventes resultados.
