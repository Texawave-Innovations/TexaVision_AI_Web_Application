<#
 Registers (or removes) a Windows scheduled task that runs scripts\backup-db.ps1 every day (default 02:30), keeping the newest
 -Keep dumps (backup-db.ps1 prunes only files named texavision_*.dump in the backup folder).
 Usage:  powershell -File scripts\schedule-backup.ps1 [-Time 02:30] [-Keep 14]      # create / update
         powershell -File scripts\schedule-backup.ps1 -Remove                         # delete the task
         powershell -File scripts\schedule-backup.ps1 -WhatIf                         # show what would be done, change nothing
 Runs as the current user (no stored password; only while that user is logged on). On Linux/Docker hosts use cron instead, e.g.
   30 2 * * *  docker compose -f deploy/docker-compose.yml exec -T db pg_dump -U texavision -Fc texavision > /backups/tv_$(date +\%F).dump
#>
param([string]$Time = '02:30', [int]$Keep = 14, [switch]$Remove, [switch]$WhatIf)
$ErrorActionPreference = 'Stop'
$name = 'TexaVision-DB-Backup'
$script = Join-Path $PSScriptRoot 'backup-db.ps1'
if ($Remove) {
    if ($WhatIf) { Write-Host "Would remove scheduled task $name"; exit 0 }
    Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed $name (if it existed). Existing backups are untouched."; exit 0
}
if ($Time -notmatch '^([01]\d|2[0-3]):[0-5]\d$') { throw 'Time must be HH:mm (24-hour)' }
$arg = "-NoProfile -ExecutionPolicy Bypass -File `"$script`" -Keep $Keep"
if ($WhatIf) { Write-Host "Would register $name daily at $Time : powershell.exe $arg"; exit 0 }
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Description 'Daily PostgreSQL backup for TexaVision AI' -Force | Out-Null
Write-Host "Registered $name daily at $Time (keeps $Keep dumps)."
