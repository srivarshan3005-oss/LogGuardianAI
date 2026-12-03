<#
.SYNOPSIS  Starts the LogGuardianAI backend (FastAPI, port 8000) and frontend (Vite, port 5173) in the background.
.DESCRIPTION
  Logs go to logs\*.log. Process ids are saved in .run\pids.json so stop.ps1 only stops what this script started.
  Reports success only after the health endpoints actually answer.
.PARAMETER Reload     Auto-reload the backend on code changes (development).
.PARAMETER NoFrontend Start only the backend.
.PARAMETER TimeoutSec How long to wait for each service to become healthy (default 90).
#>
[CmdletBinding()]
param([switch]$Reload, [switch]$NoFrontend, [int]$TimeoutSec = 90)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/_common.ps1')
$root = $script:Root

$venvPython = Get-VenvPython
if (-not $venvPython -or -not (Test-Path (Join-Path $root 'backend/.env'))) { throw 'Not set up yet. Run .\setup.ps1 first.' }
$npm = Get-NpmCommand
if (-not $NoFrontend) {
    if (-not $npm) { throw 'npm not found. Install Node.js 20+ (or use -NoFrontend).' }
    if (-not (Test-Path (Join-Path $root 'frontend/node_modules'))) { throw 'Frontend packages missing. Run .\setup.ps1 first.' }
}

$pidFile = Get-PidFile
if (Test-Path $pidFile) {
    $old = Get-Content $pidFile -Raw | ConvertFrom-Json
    $alive = @($old.processes | Where-Object { Test-ProcessAlive ([int]$_.pid) })
    if ($alive.Count -gt 0) { throw 'LogGuardianAI appears to be running already. Use .\stop.ps1 first.' }
    Remove-Item $pidFile -Force
}
foreach ($p in @(8000, $(if (-not $NoFrontend) { 5173 }))) {
    if ($p -and (Test-TcpPort '127.0.0.1' $p 500)) { throw "Port $p is already in use by another program." }
}
$ep = Get-DatabaseEndpoint
if ($ep -and -not (Test-TcpPort $ep.Host $ep.Port)) { throw "PostgreSQL is not reachable at $($ep.Host):$($ep.Port). Start the PostgreSQL service first." }

New-Item -ItemType Directory -Force -Path (Join-Path $root 'logs'), (Join-Path $root '.run') | Out-Null
$started = New-Object System.Collections.ArrayList
function Stop-Started { foreach ($s in $started) { Stop-ProcessTree ([int]$s.pid) } }

try {
    Write-Step 'Starting backend'
    $uvicornArgs = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
    if ($Reload) { $uvicornArgs += '--reload' }
    $env:PYTHONUTF8 = '1'   # Windows redirects use the ANSI code page by default; keep logs from failing on non-ASCII text
    $be = Start-Background $venvPython $uvicornArgs (Join-Path $root 'backend') (Join-Path $root 'logs/backend.out.log') (Join-Path $root 'logs/backend.err.log')
    [void]$started.Add(@{ name = 'backend'; pid = $be.Id })
    if (-not (Wait-Http 'http://127.0.0.1:8000/api/health' $TimeoutSec)) {
        $tail = ''
        $errLog = Join-Path $root 'logs/backend.err.log'
        if (Test-Path $errLog) { $tail = (Get-Content $errLog -Tail 15) -join "`n" }
        throw "Backend did not become healthy within $TimeoutSec s. Last log lines:`n$tail"
    }
    Write-Ok 'Backend is healthy: http://127.0.0.1:8000/api/health'

    if (-not $NoFrontend) {
        Write-Step 'Starting frontend'
        $fe = Start-Background $npm @('run', 'dev') (Join-Path $root 'frontend') (Join-Path $root 'logs/frontend.out.log') (Join-Path $root 'logs/frontend.err.log')
        [void]$started.Add(@{ name = 'frontend'; pid = $fe.Id })
        if (-not (Wait-Http 'http://localhost:5173' $TimeoutSec)) { throw "Frontend did not answer within $TimeoutSec s. See logs\frontend.err.log." }
        Write-Ok 'Frontend is serving: http://localhost:5173'
    }
    @{ started = (Get-Date).ToString('o'); processes = @($started) } | ConvertTo-Json -Depth 4 | Set-Content -Path $pidFile -Encoding UTF8
} catch {
    Write-Fail $_.Exception.Message
    Stop-Started
    exit 1
}

Write-Host ""
Write-Host 'LogGuardianAI is running.' -ForegroundColor Green
Write-Host '  App:      http://localhost:5173'
Write-Host '  API docs: http://localhost:8000/docs'
Write-Host '  Login:    INITIAL_ADMIN_USERNAME / INITIAL_ADMIN_PASSWORD from backend\.env'
Write-Host '  Logs:     logs\    Stop with: .\stop.ps1'
