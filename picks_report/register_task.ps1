# Registers \Trading\picks_report: Mon-Fri 23:00 Irish time, after the 22:45 tracker/sync.
# Action 1 writes the reports; action 2 rebuilds the website and uploads it to S3.
# Same settings as \Trading\claude_scan (S4U, wake to run, no second copy if one is running).
# Run once from an elevated PowerShell:  powershell -ExecutionPolicy Bypass -File picks_report\register_task.ps1
$cmd = 'cd /d C:\Users\marti\trading_agent && claude -p "/picks_report" --dangerously-skip-permissions >> logs\picks_report.log 2>&1'
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $cmd"
# Second action (added 2026-12-14): the 22:45 upload runs BEFORE these reports exist, so the
# website showed the previous day's reports. Rebuild and re-upload once the reports are written.
$up = 'cd /d C:\Users\marti\trading_agent && C:\Users\marti\AppData\Local\Programs\Python\Python311\python.exe UI\aws_loaders\load_site.py --build >> logs\load_site_after_picks.log 2>&1'
$upload = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $up"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "23:00"
$principal = New-ScheduledTaskPrincipal -UserId "marti" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskPath "\Trading\" -TaskName "picks_report" -Action $action, $upload -Trigger $trigger `
    -Principal $principal -Settings $settings -Force
