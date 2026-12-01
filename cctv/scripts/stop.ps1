# Stops only the processes started by start.ps1 (tracked in logs\pids.txt).
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root 'logs\pids.txt'
if (-not (Test-Path $pidFile)) { Write-Host 'Nothing to stop (no pid file).'; exit 0 }
foreach ($id in (Get-Content $pidFile | Where-Object { $_ -match '^\d+$' })) {
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    # /T also kills child processes (the venv launcher spawns the real python as a child)
    if ($p) { taskkill /PID $id /T /F | Out-Null; Write-Host "Stopped $($p.ProcessName) ($id)" }
}
Remove-Item $pidFile -Force
