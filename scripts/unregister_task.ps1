param([string]$TaskName = "CricketAnalytics-RunAll")
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Removed '$TaskName'."
