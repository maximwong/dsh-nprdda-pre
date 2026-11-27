param(
    [Parameter(Mandatory)]
    [string]$PreExe,
    [string]$PythonExe,
    [string]$InstallHome = (Join-Path $env:LOCALAPPDATA 'NPRDDA-Pre')
)

$ErrorActionPreference = 'Stop'
$PreExe = (Get-Item -LiteralPath $PreExe).FullName
if (-not (Test-Path -LiteralPath $PreExe -PathType Leaf) -or [IO.Path]::GetExtension($PreExe) -ne '.exe') {
    throw 'PreExe must point to the installed NPR-DDA S.2D-Pre V1.1 executable.'
}
$InstallHome = [IO.Path]::GetFullPath($InstallHome)
$venv = Join-Path $InstallHome 'venv'
$python = Join-Path $venv 'Scripts/python.exe'
$source = Join-Path $PSScriptRoot 'engine'
$engine = Join-Path $InstallHome 'engine'
$ribbon = Join-Path $engine 'ribbon'
New-Item -ItemType Directory -Path $ribbon -Force | Out-Null

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    if ($PythonExe) {
        & $PythonExe -m venv $venv
    } else {
        & py -3.13 -m venv $venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the dedicated Python environment.' }
}
$requirements = Join-Path $source 'requirements.txt'
$uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($uv) {
    & $uv.Source pip install --python $python -r $requirements
} else {
    & $python -m pip install -r $requirements
}
if ($LASTEXITCODE -ne 0) { throw 'Could not install the Python dependencies.' }
foreach ($name in @('geometry.py', 'jobs.py', 'pre_driver.py', 'requirements.txt', 'server.py', 'verify_mcp.py')) {
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination $engine
}
Get-ChildItem -LiteralPath (Join-Path $source 'ribbon') -File -Filter '*.png' | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $ribbon
}
$settings = Join-Path $InstallHome 'settings.json'
$pending = Join-Path $InstallHome 'settings.tmp'
[IO.File]::WriteAllText($pending, (ConvertTo-Json -InputObject @{ pre_exe = $PreExe }))
if ([IO.File]::Exists($settings)) {
    [IO.File]::Replace($pending, $settings, $null)
} else {
    [IO.File]::Move($pending, $settings)
}
Write-Output "NPR-DDA Pre helper ready in $InstallHome"
