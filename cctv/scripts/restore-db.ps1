<#
 Restores a backup (.dump) into a SEPARATE database (default texavision_restore) so the live database is never overwritten.
 After checking the restored copy you can switch DATABASE_URL to it, or swap names manually (see docs/BACKUP_RESTORE.md).
 Usage:  powershell -File scripts\restore-db.ps1 -Dump backups\texavision_20261204_120000.dump [-TargetDb texavision_restore]
#>
param([Parameter(Mandatory)][string]$Dump, [string]$TargetDb = 'texavision_restore')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path $Dump)) { throw "Dump not found: $Dump" }
$line = Select-String -Path (Join-Path $root 'backend\.env') -Pattern '^\s*DATABASE_URL_SYNC\s*=' | Select-Object -First 1
$url = ($line.Line -split '=', 2)[1].Trim().Trim('"').Trim("'")
if ($url -notmatch '^[a-z+0-9]+://(?<u>[^:]+):(?<p>[^@]*)@(?<h>[^:/]+)(:(?<port>\d+))?/(?<d>[^?]+)') { throw 'Unrecognised DATABASE_URL_SYNC format' }
$m = $Matches
if ($TargetDb -eq $m['d']) { throw "Refusing to restore over the live database '$TargetDb'. Choose another -TargetDb." }
if ($TargetDb -notmatch '^[A-Za-z0-9_]+$') { throw 'TargetDb may only contain letters, digits and underscore' }
function Find-Tool($n) { $c = (Get-Command $n -ErrorAction SilentlyContinue).Source; if ($c) { return $c }; (Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\$n.exe" | Sort-Object FullName -Descending | Select-Object -First 1).FullName }
$psql = Find-Tool 'psql'; $pgrestore = Find-Tool 'pg_restore'
if (-not $psql -or -not $pgrestore) { throw 'psql / pg_restore not found' }
$port = if ($m['port']) { $m['port'] } else { '5432' }
$user = [System.Uri]::UnescapeDataString($m['u'])
$env:PGPASSWORD = [System.Uri]::UnescapeDataString($m['p'])
try {
    $exists = & $psql -h $m['h'] -p $port -U $user -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$TargetDb'"
    if (-not $exists) {
        & $psql -h $m['h'] -p $port -U $user -d postgres -c "CREATE DATABASE $TargetDb"
        if ($LASTEXITCODE -ne 0) { throw "Could not create database $TargetDb (the DB user needs CREATEDB, or create it as an admin first and re-run)." }
    }
    else { Write-Host "Database $TargetDb already exists; restoring into it with --clean --if-exists." }
    & $pgrestore -h $m['h'] -p $port -U $user -d $TargetDb --no-owner --clean --if-exists $Dump
    if ($LASTEXITCODE -ne 0) { Write-Warning 'pg_restore reported warnings/errors (see above).' }
    $n = & $psql -h $m['h'] -p $port -U $user -d $TargetDb -tAc "SELECT count(*) FROM organizations"
    Write-Host "Restored into $TargetDb. organizations rows: $n"
} finally { Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue }
