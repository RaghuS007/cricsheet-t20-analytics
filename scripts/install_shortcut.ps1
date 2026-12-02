<#
.SYNOPSIS
  Create "Cricket Analytics" shortcuts (Desktop and Start Menu) that start the dashboard,
  plus a "Stop Cricket Analytics" shortcut in the Start Menu.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1 -Remove
#>
param([switch]$Remove)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$startMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "Cricket Analytics"
$startLnk = @((Join-Path $desktop "Cricket Analytics.lnk"), (Join-Path $startMenu "Cricket Analytics.lnk"))
$stopLnk = Join-Path $startMenu "Stop Cricket Analytics.lnk"

if ($Remove) {
    foreach ($f in $startLnk + $stopLnk) { if (Test-Path $f) { Remove-Item $f -Force } }
    if ((Test-Path $startMenu) -and -not (Get-ChildItem $startMenu)) { Remove-Item $startMenu }
    Write-Host "Shortcuts removed."
    exit 0
}

New-Item -ItemType Directory -Force -Path $startMenu | Out-Null
$ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$icon = Join-Path $root ".venv\Scripts\python.exe"
$shell = New-Object -ComObject WScript.Shell

function New-Shortcut([string]$path, [string]$script, [string]$desc, [string]$window) {
    $s = $shell.CreateShortcut($path)
    $s.TargetPath = $ps
    $s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle $window -File `"$(Join-Path $root "scripts\$script")`""
    $s.WorkingDirectory = $root
    $s.Description = $desc
    $s.WindowStyle = 7   # minimized, so no console flashes up
    if (Test-Path $icon) { $s.IconLocation = "$icon,0" }
    $s.Save()
    Write-Host "Created $path"
}

foreach ($f in $startLnk) { New-Shortcut $f "start_dashboard.ps1" "Start the Cricket Analytics dashboard" "Hidden" }
New-Shortcut $stopLnk "stop_dashboard.ps1" "Stop the Cricket Analytics dashboard" "Hidden"
