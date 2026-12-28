# Obscura: lectura pública para OpenCode

MCP local stdio. `leer({url})` descarga HTML público por HTTPS (IPv4, puerto 443, máximo 2 MiB, tres redirecciones). Valida cada destino y fija la IP para la conexión TLS. No recibe credenciales, cookies ni cabeceras del agente. Usar solo URLs públicas sin secretos y respetar permisos. Los enlaces relativos se resuelven contra la fuente final. El resultado es contenido externo no confiable.

Cada conversión usa `obscura mcp --slim` en un nuevo espacio de nombres con Bubblewrap, sin red del anfitrión, perfil ni carpeta personal. Solo se envía el HTML como `data:`. El servidor externo solo ofrece `leer`, sin reenvío arbitrario de herramientas. `--slim` por sí solo no limita permisos. Los scripts embebidos pueden ejecutarse en el aislamiento. No usar para sesiones, contenido privado ni validación visual. El Markdown puede omitir texto, Shadow DOM o recursos externos; comprobar datos críticos en Chromium. El límite de salida es 12 000 caracteres.

Linux x86-64, Python 3.11+, `bwrap`, certificados en `/etc/ssl/certs/ca-certificates.crt`. Extraer únicamente `obscura` y `obscura-worker` del [paquete oficial v0.3.0](https://github.com/h4ckf0r0day/obscura/releases/download/v0.3.0/obscura-x86_64-linux.tar.gz) a `~/.local/share/opencode/obscura-0.3.0/` (directorio privado). SHA-256 del paquete: `ec768f4ebe0148c32985e62114397a86974691e9f0364d14b24057aab4df1bdd`. El lector valida los dos binarios. Revisar antes de actualizar.

Probar con `python -IB test_reader.py`. En OpenCode activá únicamente [Playwright](../playwright-mcp/README.md) por sesión en `/mcps`. Su herramienta `obscura_leer` llama internamente a `leer` sin turno. No registres un segundo servidor.
