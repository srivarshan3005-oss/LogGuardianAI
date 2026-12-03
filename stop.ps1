<#
.SYNOPSIS  Stops the backend and frontend that run.ps1 started (by recorded process id, including child processes).
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/_common.ps1')

$pidFile = Get-PidFile
if (-not (Test-Path $pidFile)) { Write-Host 'Nothing to stop (no .run\pids.json).'; exit 0 }
$info = Get-Content $pidFile -Raw | ConvertFrom-Json
foreach ($p in @($info.processes)) {
    $id = [int]$p.pid
    if (Test-ProcessAlive $id) { Stop-ProcessTree $id; Write-Ok "Stopped $($p.name) (pid $id)" }
    else { Write-Host "$($p.name) (pid $id) was not running." }
}
Remove-Item $pidFile -Force
Start-Sleep -Milliseconds 500
foreach ($port in @(8000, 5173)) {
    if (Test-TcpPort '127.0.0.1' $port 500) { Write-Warn "Port $port is still in use - another process (not started by run.ps1) may own it." }
}
exit 0
