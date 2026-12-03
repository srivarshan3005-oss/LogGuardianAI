# Shared helpers for the LogGuardianAI PowerShell scripts. Dot-source; do not run directly.
# Compatible with Windows PowerShell 5.1 (the Windows 11 default) and PowerShell 7+.
$script:Root = Split-Path -Parent $PSScriptRoot

function Test-IsWindows { return ($env:OS -eq 'Windows_NT') }

function Write-Step([string]$Text) { Write-Host ""; Write-Host "== $Text ==" -ForegroundColor Cyan }
function Write-Ok([string]$Text)   { Write-Host "[ OK ] $Text" -ForegroundColor Green }
function Write-Warn([string]$Text) { Write-Host "[WARN] $Text" -ForegroundColor Yellow }
function Write-Fail([string]$Text) { Write-Host "[FAIL] $Text" -ForegroundColor Red }

function Get-VenvPython {
    $win = Join-Path $script:Root 'backend/.venv/Scripts/python.exe'
    $nix = Join-Path $script:Root 'backend/.venv/bin/python'
    if (Test-Path $win) { return $win }
    if (Test-Path $nix) { return $nix }
    return $null
}

function Get-NpmCommand {
    if (Test-IsWindows) { $c = Get-Command npm.cmd -ErrorAction SilentlyContinue } else { $c = Get-Command npm -ErrorAction SilentlyContinue }
    if ($c) { return $c.Source }
    return $null
}

# Returns @{ Path; Version } for the first python >= MinMajor.MinMinor found, else $null.
function Find-Python([int]$MinMajor = 3, [int]$MinMinor = 12) {
    foreach ($name in @('python', 'python3', 'py')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try { $out = & $cmd.Source --version 2>&1 | Out-String } catch { continue }
        if ($out -match 'Python (\d+)\.(\d+)\.(\d+)') {
            $maj = [int]$Matches[1]; $min = [int]$Matches[2]
            if ($maj -gt $MinMajor -or ($maj -eq $MinMajor -and $min -ge $MinMinor)) {
                return @{ Path = $cmd.Source; Version = "$maj.$min.$($Matches[3])" }
            }
        }
    }
    return $null
}

function Test-TcpPort([string]$HostName, [int]$Port, [int]$TimeoutMs = 1500) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) { return $false }
        $client.EndConnect($iar)
        return $true
    } catch { return $false } finally { $client.Close() }
}

# Reads KEY=VALUE from backend\.env (or .env.example when -Example). Returns '' if absent.
function Get-EnvValue([string]$Key, [switch]$Example) {
    $file = Join-Path $script:Root 'backend/.env'
    if ($Example -or -not (Test-Path $file)) { $file = Join-Path $script:Root 'backend/.env.example' }
    if (-not (Test-Path $file)) { return '' }
    foreach ($line in Get-Content $file) {
        if ($line -match "^\s*$([regex]::Escape($Key))=(.*)$") { return $Matches[1].Trim() }
    }
    return ''
}

function Get-DatabaseEndpoint {
    $url = $env:DATABASE_URL
    if (-not $url) { $url = Get-EnvValue 'DATABASE_URL' }
    if ($url -match '^[a-z+0-9]+://(?:[^@/]*@)?([^:/]+)(?::(\d+))?/') {
        $port = 5432
        if ($Matches[2]) { $port = [int]$Matches[2] }
        return @{ Host = $Matches[1]; Port = $port }
    }
    return $null
}

# Runs a native command and throws if it exits non-zero.
function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed (exit $LASTEXITCODE): $Exe $($Arguments -join ' ')" }
}

function Get-PidFile { return (Join-Path $script:Root '.run/pids.json') }

function Test-ProcessAlive([int]$ProcId) {
    return [bool](Get-Process -Id $ProcId -ErrorAction SilentlyContinue)
}

function Stop-ProcessTree([int]$ProcId) {
    if (-not (Test-ProcessAlive $ProcId)) { return }
    if (Test-IsWindows) {
        & taskkill.exe /PID $ProcId /T /F | Out-Null
    } else {
        foreach ($child in @(& pgrep -P $ProcId 2>$null)) { if ($child) { Stop-ProcessTree ([int]$child) } }
        Stop-Process -Id $ProcId -Force -ErrorAction SilentlyContinue
    }
}

function Wait-Http([string]$Url, [int]$TimeoutSec = 60) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 400) { return $true }
        } catch { }
        Start-Sleep -Milliseconds 700
    }
    return $false
}

# Starts a hidden background process with redirected logs; returns the Process object.
function Start-Background([string]$Exe, [string[]]$Arguments, [string]$WorkDir, [string]$OutLog, [string]$ErrLog) {
    $splat = @{ FilePath = $Exe; ArgumentList = $Arguments; WorkingDirectory = $WorkDir; RedirectStandardOutput = $OutLog; RedirectStandardError = $ErrLog; PassThru = $true }
    if (Test-IsWindows) { $splat['WindowStyle'] = 'Hidden' }
    return (Start-Process @splat)
}
