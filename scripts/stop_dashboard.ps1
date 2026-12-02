<#
.SYNOPSIS
  Stop the Cricket Analytics dashboard started by start_dashboard.ps1 (or `streamlit run`).

.DESCRIPTION
  Stops the Python process listening on the port, but only if it is this project's Streamlit.
  Ollama is left running (other apps may use it).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\stop_dashboard.ps1
#>
param([int]$Port = 8501)
$ErrorActionPreference = "Stop"

$conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if (-not $conns) {
    Write-Host "Dashboard is not running on port $Port."
    exit 0
}
foreach ($procId in ($conns.OwningProcess | Sort-Object -Unique)) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId = $procId"
    if ($p -and $p.CommandLine -match "streamlit") {
        Stop-Process -Id $procId -Force
        Write-Host "Stopped dashboard (PID $procId)."
    } else {
        Write-Host "Port $Port is used by PID $procId ($($p.Name)), which is not the dashboard. Left alone."
    }
}
