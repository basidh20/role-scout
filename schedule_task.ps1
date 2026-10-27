# Registers a Windows scheduled task that runs the internship search every 12 hours
# (08:00 and 20:00). If the laptop was off or asleep, it runs as soon as it can.
# Run once:  powershell -ExecutionPolicy Bypass -File schedule_task.ps1
# Remove:    Unregister-ScheduledTask -TaskName "Internship Agent - Search" -Confirm:$false

$folder  = Split-Path -Parent $MyInvocation.MyCommand.Path
$action  = New-ScheduledTaskAction -Execute "$folder\run_search.bat" -WorkingDirectory $folder
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddHours(8) `
             -RepetitionInterval (New-TimeSpan -Hours 12)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
             -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
             -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "Internship Agent - Search" -Action $action -Trigger $trigger `
  -Settings $settings -Description "Finds new internships every 12 hours and updates Internship_Tracker.xlsx" -Force
Write-Host "Scheduled: every 12 hours from 08:00 (runs late if the laptop was off)."
