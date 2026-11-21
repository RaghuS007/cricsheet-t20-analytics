<#
.SYNOPSIS
  Register a daily Windows scheduled task that runs `cricket run-all`.

.DESCRIPTION
  Current-user task, no admin rights needed. Runs while you are logged on (so failure toasts are
  visible); if the laptop was asleep or off at the scheduled time it runs as soon as possible
  afterwards (StartWhenAvailable). A second instance is never started while one is running.
  Exit codes: 0 ok, 1 failed (an alert was raised), 2 another run held the lock.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Time 06:30
#>
param(
    [string]$Time = "06:30",
    [string]$TaskName = "CricketAnalytics-RunAll"
)
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root ".venv\Scripts\cricket.exe"
if (-not (Test-Path $exe)) { throw "Not found: $exe. Create the venv and run: pip install -e .[app]" }

$action = New-ScheduledTaskAction -Execute $exe -Argument "run-all" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force `
    -Description "Cricsheet -> DuckDB -> dbt -> DQ gate -> dashboard snapshot (cricket run-all)" | Out-Null

Write-Host "Registered '$TaskName' daily at $Time."
Write-Host "Run now:      Start-ScheduledTask -TaskName $TaskName"
Write-Host "Last result:  Get-ScheduledTaskInfo -TaskName $TaskName | Select LastRunTime, LastTaskResult"
Write-Host "Logs:         $root\logs\pipeline.jsonl   Alerts: $root\logs\alerts.log"
