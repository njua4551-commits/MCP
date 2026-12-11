#!/usr/bin/env fish

read --local --silent --prompt-str 'Pega el token de la extensión Playwright: ' entrada; or exit 1
set -l token (string trim -- "$entrada" | string replace -r '^PLAYWRIGHT_MCP_EXTENSION_TOKEN=' '')
if not string match -qr '^[A-Za-z0-9_-]+$' -- "$token"
    echo 'Token vacío o no válido. Se conservó el anterior.' >&2
    exit 1
end

set -l directorio ~/.config/opencode
mkdir -p -- "$directorio"; or exit 1
set -l temporal (mktemp "$directorio/.playwright-extension.XXXXXXXX"); or exit 1
printf '%s' "$token" >"$temporal"; and mv -fT -- "$temporal" "$directorio/playwright-extension.token"
or begin
    rm -f -- "$temporal"
    exit 1
end
echo 'Token de Playwright guardado.'
