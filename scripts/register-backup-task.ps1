# OPTIONAL. Registers a Windows scheduled task that runs scripts\backup.ps1 -Scheduled every day,
# as the current user (who owns the backup folder and the .env file). Nothing runs elevated.
#   .\scripts\register-backup-task.ps1              -> daily at 02:30
#   .\scripts\register-backup-task.ps1 -At 23:00
#   .\scripts\register-backup-task.ps1 -WhenLoggedOff -> also runs when nobody is logged on (needs an elevated console)
#   .\scripts\register-backup-task.ps1 -Remove      -> unregisters the task
# Default: runs while the current user is logged on (no administrator rights needed); if the time was
# missed, it runs as soon as possible afterwards.
# MySQL must be running at that time (scripts\start-mysql.ps1).
param([string]$At = '02:30', [switch]$WhenLoggedOff, [switch]$Remove)
. (Join-Path $PSScriptRoot '_common.ps1')

$name = 'CORPUS AI - respaldo diario'
if ($Remove) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    Write-Ok "Task '$name' removed (if it existed)."
    return
}

$script = Join-Path $PSScriptRoot 'backup.ps1'
$arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`" -Scheduled"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments -WorkingDirectory $ProjectRoot
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType $(if ($WhenLoggedOff) { 'S4U' } else { 'Interactive' }) -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force -ErrorAction Stop | Out-Null
Write-Ok "Task '$name' registered: daily at $At."
