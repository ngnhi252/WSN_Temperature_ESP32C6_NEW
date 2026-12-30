<#
 Chay WSN Temperature Local Dashboard Server (FastAPI + WebSocket + SQLite + Web UI).

 Vi du:
   .\tools\run_dashboard.ps1                     # mo server roi chon cong COM tren web (nho cho lan sau)
   .\tools\run_dashboard.ps1 -Port COM12         # noi luon gateway COM12
   .\tools\run_dashboard.ps1 -Port COM12 -NodePorts "N=COM7,N1=COM10"   # noi luon ca cong node
   .\tools\run_dashboard.ps1 -Simulate           # che do gia lap 5 node de thu giao dien
#>
param(
    [string]$Port = "",
    [string]$NodePorts = "",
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
if ($NodePorts) {
    $argsList += @('--node-ports', $NodePorts)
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
