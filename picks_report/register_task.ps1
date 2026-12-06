# Registers \Trading\picks_report: Mon-Fri 23:00 Irish time, after the 22:45 tracker/sync.
# Same settings as \Trading\claude_scan (S4U, wake to run, no second copy if one is running).
# Run once from an elevated PowerShell:  powershell -ExecutionPolicy Bypass -File picks_report\register_task.ps1
$cmd = 'cd /d C:\Users\marti\trading_agent && claude -p "/picks_report" --dangerously-skip-permissions >> logs\picks_report.log 2>&1'
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $cmd"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "23:00"
$principal = New-ScheduledTaskPrincipal -UserId "marti" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskPath "\Trading\" -TaskName "picks_report" -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Force
