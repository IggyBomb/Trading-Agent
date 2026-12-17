# Registers \Trading\refresh_live: Mon-Fri every 15 minutes, 08:30-21:30 Irish time
# (30 min after the 09:00 CET European open, to 30 min after the New York close): 53 runs,
# of which 16:00 and 16:15 skip themselves (the pipeline is using Yahoo). Every 15 minutes
# since 2026-12-15 (hourly 2026-12-14).
# 16:30 is the first run after the 16:00 pre-session pipeline, which is done by then.
# Same logon as the other trading tasks (S4U: runs whether or not you are logged on).
# Run once from an elevated PowerShell:
#   powershell -ExecutionPolicy Bypass -File UI\refresh_price\register_task.ps1
# Running it again replaces the task (-Force), so it is also how to change it.
#
# Settings, and why:
#   on battery        start and keep running - it is a laptop, the default would skip every run
#   no WakeToRun      a sleeping laptop is not woken 53 times a day; the run is simply missed
#   StartWhenAvailable if the laptop sleeps through 08:30, run once on waking and keep the
#                     15-minute repeats going. Without it Windows drops the WHOLE day: on
#                     17 Dec 2026 the laptop woke at 11:11 and every repeat was logged as
#                     "missed its schedule" (event 153), so the site kept the 16 Dec close.
#   IgnoreNew         never two copies at once if one run is slow
#   10-minute limit   a normal run takes ~10 s; a hung Yahoo download is stopped
$py  = 'C:\Users\marti\AppData\Local\Programs\Python\Python311\python.exe'
$cmd = "cd /d C:\Users\marti\trading_agent && $py UI\refresh_price\refresh_live.py >> logs\refresh_live_cron.log 2>&1"
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $cmd"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "08:30"
# a weekly trigger cannot repeat by itself: borrow the repetition of a one-off trigger.
# Duration 13h10m, not 13h: the repetition window's end is exclusive, so with exactly 13 hours
# (08:30 + 13h = 21:30) the 21:30 run - the one with the US close - never fired (14 Dec 2026).
# 13h10m ends at 21:40, so 21:30 is the last run and 21:45 never starts.
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At "08:30" `
    -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Hours 13 -Minutes 10)).Repetition
$principal = New-ScheduledTaskPrincipal -UserId "marti" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
Register-ScheduledTask -TaskPath "\Trading\" -TaskName "refresh_live" -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Force
