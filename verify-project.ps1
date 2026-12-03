<#
.SYNOPSIS  Runs the project's real verification suite and writes reports\verification-report.(md|json).
.DESCRIPTION
  Every step ends as PASSED, FAILED or BLOCKED (cannot run here, with the reason). Nothing is assumed to pass.
  Requires: .\setup.ps1 -Dev has been run, PostgreSQL running with the credentials in backend\tests\conftest.py
  (postgres / logguardian_dev on localhost:5432) - the test suite uses its own database 'logguardian_test'.
.PARAMETER SkipBackendTests  Skip pytest (takes a few minutes).
.PARAMETER SkipFrontend      Skip lint, unit tests and production build.
.PARAMETER SkipRuntime       Skip the start/health/login/stop smoke test.
#>
[CmdletBinding()]
param([switch]$SkipBackendTests, [switch]$SkipFrontend, [switch]$SkipRuntime)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/_common.ps1')
$root = $script:Root
$results = New-Object System.Collections.ArrayList

function Add-Step([string]$Name, [string]$Status, [string]$Detail, [string]$Command = '') {
    [void]$results.Add([pscustomobject]@{ step = $Name; status = $Status; detail = $Detail; command = $Command })
    $line = "{0,-34} {1,-8} {2}" -f $Name, $Status, $Detail
    switch ($Status) { 'PASSED' { Write-Ok $line } 'BLOCKED' { Write-Warn $line } default { Write-Fail $line } }
}
function Invoke-Capture([string]$Exe, [string[]]$Arguments, [string]$WorkDir) {
    Push-Location $WorkDir
    $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $env:NO_COLOR = '1'; $env:FORCE_COLOR = '0'
    try { $out = & $Exe @Arguments 2>&1 | Out-String; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $prev; Pop-Location }
    $out = [regex]::Replace($out, ([string][char]27) + '\[[0-9;]*[A-Za-z]', '')
    return @{ Output = $out; Code = $code }
}

$venvPython = Get-VenvPython
$npm = Get-NpmCommand
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'

Write-Step 'LogGuardianAI verification'
& (Join-Path $root 'check-environment.ps1') -Quiet
if ($LASTEXITCODE -eq 0) { Add-Step 'Environment (required items)' 'PASSED' 'All required prerequisites present' '.\check-environment.ps1' }
else { Add-Step 'Environment (required items)' 'FAILED' 'Run .\check-environment.ps1 for details' '.\check-environment.ps1' }

$dbReady = $false
if (-not $venvPython) {
    Add-Step 'Backend setup' 'BLOCKED' 'backend\.venv missing - run .\setup.ps1 -Dev first'
} else {
    $testUrl = 'postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/logguardian_test'
    $r = Invoke-Capture $venvPython @((Join-Path $root 'scripts/ensure_database.py'), $testUrl) $root
    if ($r.Code -eq 0) { $dbReady = $true; Add-Step 'Test database available' 'PASSED' $r.Output.Trim() 'scripts\ensure_database.py' }
    else { Add-Step 'Test database available' 'BLOCKED' ("PostgreSQL test database unavailable: " + $r.Output.Trim()) }
}

if ($dbReady) {
    # Fresh-install migration check on a throwaway database, then drop it.
    $tmpDb = 'logguardian_verify_tmp'
    $tmpUrl = "postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/$tmpDb"
    $drop = "import psycopg2;c=psycopg2.connect(host='localhost',user='postgres',password='logguardian_dev',dbname='postgres');c.autocommit=True;c.cursor().execute('DROP DATABASE IF EXISTS $tmpDb');c.close()"
    try {
        [void](Invoke-Capture $venvPython @('-c', $drop) $root)
        $r = Invoke-Capture $venvPython @((Join-Path $root 'scripts/ensure_database.py'), $tmpUrl) $root
        if ($r.Code -ne 0) { throw $r.Output }
        $env:DATABASE_URL = $tmpUrl
        $up = Invoke-Capture $venvPython @('-m', 'alembic', 'upgrade', 'head') $backend
        $cur = Invoke-Capture $venvPython @('-m', 'alembic', 'current') $backend
        $heads = Invoke-Capture $venvPython @('-m', 'alembic', 'heads') $backend
        $down = Invoke-Capture $venvPython @('-m', 'alembic', 'downgrade', '-1') $backend
        $up2 = Invoke-Capture $venvPython @('-m', 'alembic', 'upgrade', 'head') $backend
        $headCount = @(($heads.Output -split "`n") | Where-Object { $_ -match '\(head\)' }).Count
        if ($up.Code -eq 0 -and $cur.Output -match '\(head\)' -and $headCount -eq 1 -and $down.Code -eq 0 -and $up2.Code -eq 0) {
            Add-Step 'Migrations: fresh install + round trip' 'PASSED' 'upgrade head, single head, downgrade -1, upgrade head' 'alembic upgrade head / downgrade -1 / upgrade head'
        } else { Add-Step 'Migrations: fresh install + round trip' 'FAILED' ("upgrade=$($up.Code) heads=$headCount down=$($down.Code) re-up=$($up2.Code)") }
    } catch { Add-Step 'Migrations: fresh install + round trip' 'FAILED' $_.Exception.Message }
    finally { Remove-Item Env:\DATABASE_URL -ErrorAction SilentlyContinue; [void](Invoke-Capture $venvPython @('-c', $drop) $root) }

    if ($SkipBackendTests) { Add-Step 'Backend tests (pytest)' 'BLOCKED' 'Skipped by -SkipBackendTests' }
    else {
        $r = Invoke-Capture $venvPython @('-m', 'pytest', '-q', '--no-header', '-p', 'no:cacheprovider', '-W', 'ignore') $backend
        $summary = (($r.Output -split "`n") | Where-Object { $_ -match '\d+ (passed|failed|error)' } | Select-Object -Last 1)
        if ($r.Code -eq 0) { Add-Step 'Backend tests (pytest)' 'PASSED' "$summary".Trim() 'python -m pytest -q' }
        else { Add-Step 'Backend tests (pytest)' 'FAILED' "$summary".Trim() 'python -m pytest -q' }
    }
}

if ($dbReady -and $env:LG_LIVE_OLLAMA_URL -and $env:LG_LIVE_OLLAMA_MODEL) {
    $r = Invoke-Capture $venvPython @('-m', 'pytest', 'tests/live', '-q', '--no-header', '-p', 'no:cacheprovider', '-W', 'ignore') $backend
    $summary = (($r.Output -split "`n") | Where-Object { $_ -match '\d+ (passed|failed|error)' } | Select-Object -Last 1)
    if ($r.Code -eq 0) { Add-Step 'Live Ollama integration tests' 'PASSED' "$summary".Trim() 'pytest tests/live' } else { Add-Step 'Live Ollama integration tests' 'FAILED' "$summary".Trim() 'pytest tests/live' }
} else { Add-Step 'Live Ollama integration tests' 'BLOCKED' 'Set LG_LIVE_OLLAMA_URL and LG_LIVE_OLLAMA_MODEL (a model already pulled in Ollama) to run them' }

if ($venvPython) {
    $r = Invoke-Capture $venvPython @('-m', 'pip_audit', '-r', (Join-Path $backend 'requirements.txt'), '--no-deps', '--disable-pip') $root
    if ($r.Output -match 'No module named pip_audit') { Add-Step 'Python dependency audit' 'BLOCKED' 'pip-audit not installed (pip install pip-audit)' }
    elseif ($r.Code -eq 0) { Add-Step 'Python dependency audit' 'PASSED' 'pip-audit: no known vulnerabilities' 'pip-audit -r backend/requirements.txt' }
    elseif ($r.Output -match 'No matching distribution|Connection|resolve|Temporary failure|timed out') { Add-Step 'Python dependency audit' 'BLOCKED' 'Could not reach the vulnerability database (offline?)' }
    else { Add-Step 'Python dependency audit' 'FAILED' ((($r.Output -split "`n") | Select-Object -First 3) -join ' ').Trim() 'pip-audit' }
}

if ($SkipFrontend) { Add-Step 'Frontend lint/tests/build' 'BLOCKED' 'Skipped by -SkipFrontend' }
elseif (-not $npm -or -not (Test-Path (Join-Path $frontend 'node_modules'))) { Add-Step 'Frontend lint/tests/build' 'BLOCKED' 'Node/npm or frontend\node_modules missing - run .\setup.ps1' }
else {
    foreach ($s in @(@('Frontend lint', @('run', 'lint')), @('Frontend unit tests (vitest)', @('run', 'test')), @('Frontend production build', @('run', 'build')))) {
        $r = Invoke-Capture $npm $s[1] $frontend
        $tail = (($r.Output -split "`n") | Where-Object { $_ -cmatch '^\s*Tests\s+\d+|built in|Found \d+ warnings' } | Select-Object -Last 1)
        if ($r.Code -eq 0) { Add-Step $s[0] 'PASSED' "$tail".Trim() ("npm " + ($s[1] -join ' ')) } else { Add-Step $s[0] 'FAILED' "exit $($r.Code)" ("npm " + ($s[1] -join ' ')) }
    }
    $r = Invoke-Capture $npm @('audit') $frontend
    $auditLine = (($r.Output -split "`n") | Where-Object { $_ -match 'vulnerabilit' } | Select-Object -Last 1)
    if ($r.Code -eq 0) { Add-Step 'Frontend dependency audit (npm audit)' 'PASSED' "$auditLine".Trim() 'npm audit' }
    elseif ($r.Output -match 'ENOTFOUND|EAI_AGAIN|ECONNREFUSED|network|audit endpoint') { Add-Step 'Frontend dependency audit (npm audit)' 'BLOCKED' 'Could not reach the npm registry (offline?)' }
    else { Add-Step 'Frontend dependency audit (npm audit)' 'FAILED' "$auditLine".Trim() 'npm audit' }
}

if ($SkipRuntime) { Add-Step 'Runtime smoke test' 'BLOCKED' 'Skipped by -SkipRuntime' }
elseif (-not $venvPython) { Add-Step 'Runtime smoke test' 'BLOCKED' 'Not set up' }
else {
    $stage = 'start application'
    try {
        & (Join-Path $root 'run.ps1') | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'run.ps1 failed to start the application' }
        $stage = 'readiness'
        $ready = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health/ready' -UseBasicParsing -TimeoutSec 10
        $stage = 'frontend'
        $page = Invoke-WebRequest -Uri 'http://localhost:5173' -UseBasicParsing -TimeoutSec 10
        $stage = 'admin login'
        $user = Get-EnvValue 'INITIAL_ADMIN_USERNAME'; $pass = Get-EnvValue 'INITIAL_ADMIN_PASSWORD'
        $login = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/auth/login' -Method Post -Body @{ username = $user; password = $pass } -TimeoutSec 15
        $stage = 'authenticated request'
        $stats = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/dashboard/stats' -Headers @{ Authorization = "Bearer $($login.access_token)" } -UseBasicParsing -TimeoutSec 15
        $stage = 'anonymous request'
        $anon = 0
        try { [void](Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/dashboard/stats' -UseBasicParsing -TimeoutSec 10) } catch { $anon = [int]$_.Exception.Response.StatusCode }
        if ($ready.StatusCode -eq 200 -and $page.Content -match 'id="root"' -and $stats.StatusCode -eq 200 -and ($anon -eq 401 -or $anon -eq 403)) {
            Add-Step 'Runtime smoke test' 'PASSED' "ready=200, SPA served, admin login OK, protected route 200 with token / $anon without" '.\run.ps1 + HTTP probes'
        } else { Add-Step 'Runtime smoke test' 'FAILED' "ready=$($ready.StatusCode) stats=$($stats.StatusCode) anonymous=$anon" }
    } catch {
        $hint = ''
        if ($stage -eq 'admin login') { $hint = ' INITIAL_ADMIN_PASSWORD in backend\.env only applies when the database is first seeded. If this database already existed, its admin password is the one from that first run - use it, or recreate the database.' }
        Add-Step 'Runtime smoke test' 'FAILED' ("Stage '$stage': " + $_.Exception.Message + $hint)
    }
    finally { & (Join-Path $root 'stop.ps1') | Out-Null }
}

# --- Report ---------------------------------------------------------------------------------
$reportDir = Join-Path $root 'reports'
New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
$os = if (Test-IsWindows) { 'Windows' } else { 'non-Windows' }
$meta = [ordered]@{ generated = (Get-Date).ToString('o'); os = $os; powershell = $PSVersionTable.PSVersion.ToString(); results = @($results) }
$meta | ConvertTo-Json -Depth 5 | Set-Content -Path (Join-Path $reportDir 'verification-report.json') -Encoding UTF8
$md = @("# LogGuardianAI verification report", "", "Generated: $($meta.generated)  |  OS: $os  |  PowerShell $($meta.powershell)", "", "| Step | Status | Detail |", "|---|---|---|")
foreach ($r in $results) { $md += "| $($r.step) | $($r.status) | $(($r.detail -replace '\|','/' -replace "`r?`n",' ')) |" }
$md -join "`n" | Set-Content -Path (Join-Path $reportDir 'verification-report.md') -Encoding UTF8

$failed = @($results | Where-Object { $_.status -eq 'FAILED' }).Count
$blocked = @($results | Where-Object { $_.status -eq 'BLOCKED' }).Count
Write-Host ""
Write-Host "Summary: $(@($results | Where-Object { $_.status -eq 'PASSED' }).Count) passed, $failed failed, $blocked blocked. Report: reports\verification-report.md"
if ($failed -gt 0) { exit 1 }
exit 0
