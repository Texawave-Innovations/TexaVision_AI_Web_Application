# Starts MediaMTX + the FastAPI backend (which also serves the built dashboard) and opens the browser.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root 'logs'; New-Item -ItemType Directory -Force $logs | Out-Null
$pidFile = Join-Path $logs 'pids.txt'

if (Test-Path $pidFile) {
    $alive = Get-Content $pidFile | Where-Object { $_ -match '^\d+$' -and (Get-Process -Id $_ -ErrorAction SilentlyContinue) }
    if ($alive) { Write-Host "Already running (PIDs: $($alive -join ', ')). Run STOP-CCTV.cmd first."; exit 1 }
}
$mtx = Join-Path $root 'tools\mediamtx\mediamtx.exe'
$py  = Join-Path $root '.venv\Scripts\python.exe'
foreach ($f in $mtx, $py, (Join-Path $root 'frontend\dist\index.html')) {
    if (-not (Test-Path $f)) { Write-Host "Missing: $f  (see README: Setup)"; exit 1 }
}
if (-not (Test-Path (Join-Path $root 'backend\.env'))) {
    Write-Host "Note: backend\.env not found - copy backend\.env.example to backend\.env if cameras need credentials."
}

$m = Start-Process $mtx -ArgumentList ('"' + (Join-Path $root 'mediamtx\mediamtx.yml') + '"') -WorkingDirectory (Join-Path $root 'mediamtx') `
    -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logs 'mediamtx.out.log') -RedirectStandardError (Join-Path $logs 'mediamtx.err.log')
Start-Sleep -Seconds 2
$b = Start-Process $py -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '0.0.0.0', '--port', '8000' `
    -WorkingDirectory (Join-Path $root 'backend') -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $logs 'uvicorn.out.log') -RedirectStandardError (Join-Path $logs 'uvicorn.err.log')
"$($m.Id)`n$($b.Id)" | Set-Content $pidFile

Start-Sleep -Seconds 3
Write-Host "Dashboard: http://localhost:8000   (logs in $logs)"
Start-Process 'http://localhost:8000'
