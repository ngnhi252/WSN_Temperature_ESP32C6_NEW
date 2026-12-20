<#
 Build (va nap) firmware cho mot node WSN. Chay trong cua so "ESP-IDF PowerShell" (da co idf.py).

 Vi du:
   .\tools\build_node.ps1 n1            # chi build node N1
   .\tools\build_node.ps1 n1 COM7       # build + nap + mo monitor tren COM7

 Node: n | n1 | n2 | n1_1 | n2_1
 Cau hinh moi node (ID, short address nut cha) nam trong firmware\node\cfg\<node>.defaults.
 Script luon xoa sdkconfig cua node truoc khi build de cac file .defaults duoc ap dung lai
 (sua short address trong cfg\*.defaults roi chay lai la du).
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('n', 'n1', 'n2', 'n1_1', 'n2_1')]
    [string]$Node,

    [string]$Port
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$proj = Join-Path $root 'firmware\node'

# Nut la (khong co con) dung End Device, cac nut con lai la Router
$role = if ($Node -in @('n1_1', 'n2_1')) { 'ed' } else { 'router' }

$build    = "build/$Node"
$defaults = "sdkconfig.defaults;cfg/role_$role.defaults;cfg/$Node.defaults"
$common   = @('-B', $build, '-D', "SDKCONFIG=$build/sdkconfig", '-D', "SDKCONFIG_DEFAULTS=$defaults")

Push-Location $proj
try {
    Remove-Item -Force -ErrorAction SilentlyContinue "$build/sdkconfig"

    Write-Host ">> Build node $Node (vai tro: $role)" -ForegroundColor Cyan
    idf.py @common build
    if ($LASTEXITCODE -ne 0) { throw "Build that bai" }

    if ($Port) {
        Write-Host ">> Nap va mo monitor tren $Port" -ForegroundColor Cyan
        idf.py @common -p $Port flash monitor
    }
}
finally {
    Pop-Location
}
