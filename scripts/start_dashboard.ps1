<#
.SYNOPSIS
  Start the Cricket Analytics dashboard in the background and open it in the browser.

.DESCRIPTION
  - If the dashboard is already running on the port, just opens the browser.
  - Otherwise starts Streamlit hidden (no console window), waits until it answers, then opens
    the browser. Output goes to logs\streamlit.log.
  - Starts Ollama too if it is installed but not running (the "Ask" page needs it).
  Used by the "Cricket Analytics" desktop / Start Menu shortcut (scripts\install_shortcut.ps1).
  Stop it with scripts\stop_dashboard.ps1.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\start_dashboard.ps1
  powershell -ExecutionPolicy Bypass -File scripts\start_dashboard.ps1 -Lan   # reachable from other devices on your network
#>
param(
    [int]$Port = 8501,
    [switch]$Lan,          # listen on all interfaces instead of localhost only
    [switch]$NoBrowser,
    [switch]$Quiet         # report errors on the console instead of a message box
)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$logDir = Join-Path $root "logs"
$log = Join-Path $logDir "streamlit.log"
$url = "http://localhost:$Port"
$health = "http://127.0.0.1:$Port/_stcore/health"   # not localhost: .NET tries ::1 first and times out

function Show-Error([string]$msg) {
    # The shortcut runs with no console, so show errors in a message box (-Quiet: console only).
    if ($Quiet) {
        Write-Error $msg -ErrorAction Continue
    } else {
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show($msg, "Cricket Analytics", "OK", "Error")
    }
    exit 1
}

function Test-Url([string]$u) {
    # Not Invoke-WebRequest: in Windows PowerShell 5.1 it leaks connections after failed
    # attempts, and once the per-host limit is hit every later check times out.
    $resp = $null
    try {
        $req = [System.Net.HttpWebRequest]::Create($u)
        $req.Timeout = 2000
        $req.KeepAlive = $false
        $resp = $req.GetResponse()
        return [int]$resp.StatusCode -eq 200
    } catch { return $false }
    finally { if ($resp) { $resp.Close() } }
}

if (-not (Test-Path $python)) {
    Show-Error "Python environment not found:`n$python`n`nSet it up first (README, step 1)."
}

# Already running? Just open it.
if (Test-Url $health) {
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}

# Port taken by something else?
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    $owner = (Get-Process -Id $busy[0].OwningProcess -ErrorAction SilentlyContinue).ProcessName
    Show-Error "Port $Port is already used by '$owner' but it is not the dashboard.`nClose it or run with -Port 8502."
}

# Ollama (optional): start it if installed and not answering.
if (-not (Test-Url "http://127.0.0.1:11434/api/version")) {
    $ollama = Get-Command ollama -ErrorAction SilentlyContinue
    if ($ollama) {
        Start-Process -FilePath $ollama.Source -ArgumentList "serve" -WindowStyle Hidden
    }
}

# Start Streamlit hidden. cmd /c does the log redirection so the process survives this script.
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$address = if ($Lan) { "0.0.0.0" } else { "localhost" }
$cmd = "`"$python`" -m streamlit run app\streamlit_app.py --server.port $Port --server.address $address > `"$log`" 2>&1"
Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "`"$cmd`"" -WorkingDirectory $root -WindowStyle Hidden

# Wait for it to answer (first start can take ~20 s).
$deadline = (Get-Date).AddSeconds(90)
while ((Get-Date) -lt $deadline) {
    if (Test-Url $health) {
        if (-not $NoBrowser) { Start-Process $url }
        exit 0
    }
    Start-Sleep -Milliseconds 700
}
Show-Error "The dashboard did not start within 90 seconds.`nSee $log"
