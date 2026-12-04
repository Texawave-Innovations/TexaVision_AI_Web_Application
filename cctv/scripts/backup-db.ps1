<#
 Backs up the TexaVision PostgreSQL database to backups\texavision_<timestamp>.dump (custom format, compressed).
 Reads DATABASE_URL_SYNC from backend\.env (never printed). Read-only on the database.
 Usage:  powershell -File scripts\backup-db.ps1 [-OutDir backups] [-Keep 14]
#>
param([string]$OutDir = (Join-Path (Split-Path -Parent $PSScriptRoot) 'backups'), [int]$Keep = 14)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$line = Select-String -Path (Join-Path $root 'backend\.env') -Pattern '^\s*DATABASE_URL_SYNC\s*=' | Select-Object -First 1
if (-not $line) { throw 'DATABASE_URL_SYNC not found in backend\.env' }
$url = ($line.Line -split '=', 2)[1].Trim().Trim('"').Trim("'")
if ($url -notmatch '^[a-z+0-9]+://(?<u>[^:]+):(?<p>[^@]*)@(?<h>[^:/]+)(:(?<port>\d+))?/(?<d>[^?]+)') { throw 'Unrecognised DATABASE_URL_SYNC format' }
$m = $Matches
$pgdump = (Get-Command pg_dump -ErrorAction SilentlyContinue).Source
if (-not $pgdump) { $pgdump = (Get-ChildItem 'C:\Program Files\PostgreSQL\*\bin\pg_dump.exe' | Sort-Object FullName -Descending | Select-Object -First 1).FullName }
if (-not $pgdump) { throw 'pg_dump not found (install PostgreSQL client tools or add them to PATH)' }
New-Item -ItemType Directory -Force $OutDir | Out-Null
$file = Join-Path $OutDir ("texavision_{0}.dump" -f (Get-Date -Format 'yyyyMMdd_HHmmss'))
$port = if ($m['port']) { $m['port'] } else { '5432' }
$env:PGPASSWORD = [System.Uri]::UnescapeDataString($m['p'])
try { & $pgdump -h $m['h'] -p $port -U ([System.Uri]::UnescapeDataString($m['u'])) -d $m['d'] -Fc --no-owner -f $file }
finally { Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue }
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $file)) { throw 'pg_dump failed' }
# Verify the archive is readable (catalogue listing): a corrupt or empty dump fails here instead of at restore time.
$pgrestore = Join-Path (Split-Path -Parent $pgdump) 'pg_restore.exe'
if (Test-Path $pgrestore) {
    $items = & $pgrestore -l $file 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $items -or ($items | Measure-Object).Count -lt 10) { throw "Backup verification FAILED for $file" }
    Write-Host ("Verified: archive lists {0} entries." -f ($items | Measure-Object).Count)
}
Write-Host ("Backup written: {0} ({1:N0} bytes)" -f $file, (Get-Item $file).Length)
Get-ChildItem $OutDir -Filter 'texavision_*.dump' | Sort-Object LastWriteTime -Descending | Select-Object -Skip $Keep | Remove-Item -Force
