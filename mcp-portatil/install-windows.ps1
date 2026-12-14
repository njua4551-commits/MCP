# Windows PowerShell 5.1+ / PowerShell 7, desde el repositorio completo.
[CmdletBinding()]
param([switch]$ConfigureOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$control = Join-Path $root 'windows-control-mcp'
$controller = Join-Path $control '.venv\Scripts\python.exe'
$desktop = Join-Path $root '.venv\Scripts\windows-mcp.exe'
$workspace = Join-Path $root 'bin\agent-workspace-windows.exe'
$hash = 'b440aa2344081d768ac0576df506e882475ba33566496c35ce8ba18a35de246e'
$node = Join-Path $root 'node\node.exe'
if (!(Test-Path $node)) { $node = (Get-Command node.exe).Source }
if ([int](& $node -p 'parseInt(process.versions.node)') -lt 22) { throw 'Se necesita Node.js 22+.' }
if (!(Test-Path "$control\server.py")) { throw 'Descarga el repositorio completo.' }

function Run([string]$exe, [string[]]$arguments) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "Error en $exe ($LASTEXITCODE)." }
}

Push-Location $PSScriptRoot
try {
    if (!$ConfigureOnly) {
        $uv = Join-Path $root 'tools\bin\uv.exe'
        if (!(Test-Path $uv)) { $uv = (Get-Command uv.exe).Source }
        Run (Join-Path (Split-Path $node) 'npm.cmd') @('ci','--ignore-scripts','--no-audit','--no-fund')
        Run $node @('node_modules\playwright\cli.js','install','--no-shell','chromium')
        if (!(Test-Path $desktop)) {
            $venv = Join-Path $root '.venv'
            if (Test-Path $venv) { throw "Ya existe otro entorno: $venv" }
            Run $uv @('venv','--python','3.14',$venv)
            Run $uv @('pip','install','--python',"$venv\Scripts\python.exe",'windows-mcp==0.9.1')
        }
        if (!(Test-Path $controller)) { Run $uv @('venv','--python','3.13',"$control\.venv") }
        Run $uv @('pip','install','--python',$controller,'-r',"$control\requirements.txt")
        if (!(Test-Path $workspace)) {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $tmp = New-TemporaryFile
            try {
                $url = 'https://github.com/agent-sh/agent-workspace-windows/releases/download/v0.3.0/agent-workspace-windows.exe'
                Invoke-WebRequest -UseBasicParsing $url -OutFile $tmp.FullName
                if ((Get-FileHash $tmp.FullName).Hash -ne $hash) { throw 'SHA-256 incorrecto.' }
                New-Item -ItemType Directory -Force (Split-Path $workspace) | Out-Null
                Move-Item $tmp.FullName $workspace
            } finally { Remove-Item -LiteralPath $tmp.FullName -ErrorAction SilentlyContinue }
        }
    }
    if ((Get-FileHash $workspace).Hash -ne $hash) { throw 'Revisa agent-workspace-windows.exe (v0.3.0).' }
    if (!(Test-Path $desktop) -or !(Test-Path $controller)) { throw 'Faltan los entornos Windows.' }
    $config = & $node mcp.mjs config opencode all | Out-String | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo generar el perfil.' }
    $servers = $config.mcp.servers
    $servers.'windows-real' | Add-Member -NotePropertyName environment -NotePropertyValue @{ MCP_DESKTOP_BIN = $desktop }
    $servers.'windows-virtual' | Add-Member -NotePropertyName environment -NotePropertyValue @{ MCP_PYTHON = $controller; MCP_WORKSPACE_BIN = $workspace }
    $servers.vmware.environment | Add-Member -NotePropertyName MCP_PYTHON -NotePropertyValue $controller
    $folder = Join-Path $HOME '.config\opencode'
    New-Item -ItemType Directory -Force $folder | Out-Null
    $file = Join-Path $folder 'opencode.jsonc'
    if ((Test-Path $file) -or (Test-Path "$folder\opencode.json")) {
        $file = Join-Path $PSScriptRoot 'opencode.windows.generated.json'
        Write-Host 'Configuracion existente: integra mcp.servers y permissions desde el archivo generado.'
    }
    [IO.File]::WriteAllText($file, ($config | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
    Write-Host "Perfil: $file"
} finally { Pop-Location }
