# Gmail para OpenCode

MCP local por stdio para Linux con Node 22+, Secret Service (`secret-tool`),
`xdg-open` y Zenity. Solo solicita `gmail.readonly`. `buscar` acepta consultas
de Gmail y `leer` devuelve el cuerpo por páginas, sin descargar adjuntos externos.

1. Ejecuta `npm ci` en esta carpeta y registra el servidor:
   `opencode mcp add --global gmail -- node "$PWD/server.mjs"`.
2. Activa la [API de Gmail](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
   Configura Google Auth Platform en ese proyecto. Para una cuenta personal,
   selecciona Externo y agrega tu correo en Público → Usuarios de prueba.
3. Crea un [cliente OAuth](https://console.cloud.google.com/auth/clients/create)
   de tipo Aplicación de escritorio. Descarga el JSON fuera del repositorio.
4. Ejecuta `node login.mjs`, selecciona el JSON y autoriza en tu navegador
   privado. También puedes pasar la ruta al JSON como argumento.
   El llavero guarda los datos necesarios para renovar la autorización.
   En modo de prueba Google puede pedir renovar el acceso al cabo de siete días.

Para revocar el acceso usa https://myaccount.google.com/connections.
