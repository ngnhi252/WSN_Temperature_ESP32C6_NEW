<#
 Chay WSN Temperature Local Dashboard Server (FastAPI + WebSocket + SQLite + Web UI).

 Vi du:
   .\tools\run_dashboard.ps1 -Port COM5          # ket noi truc tiep Gateway COM5
   .\tools\run_dashboard.ps1 -Simulate           # che do gia lap 5 node de thu giao dien
   .\tools\run_dashboard.ps1                     # mo server roi chon COM / Gia lap tren web
#>
param(
    [string]$Port = "",
    [int]$Baud = 115200,
    [switch]$Simulate,
    [string]$HostAddr = "0.0.0.0",
    [int]$WebPort = 8000
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venvPy = Join-Path $root 'server\.venv\Scripts\python.exe'

if (-not (Test-Path $venvPy)) {
    throw "Chua tim thay moi truong Python tai $venvPy. Hay cai dat bang: python -m venv server\.venv && server\.venv\Scripts\pip install -r server\requirements.txt"
}

$argsList = @('-m', 'server.main', '--host', $HostAddr, '--web-port', "$WebPort", '--baud', "$Baud")
if ($Port) {
    $argsList += @('--port', $Port)
}
if ($Simulate) {
    $argsList += '--simulate'
}

Push-Location $root
try {
    & $venvPy @argsList
}
finally {
    Pop-Location
}
