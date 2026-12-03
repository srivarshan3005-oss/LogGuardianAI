<#
.SYNOPSIS  Verifies the WHOLE application on this Windows machine and writes evidence to reports\windows\.
.DESCRIPTION
  Runs, in order: machine facts, prerequisites, dependency import check, static contrast guard, the project suite
  (verify-project.ps1: database, migrations, full pytest, frontend lint/vitest/build, audits, start/stop smoke test),
  an explicit start/stop lifecycle check (ports released, processes gone, twice), a direct real-Ollama check, the real
  Firefox end-to-end run (every page and workflow through the browser), and optionally the real plugin sandbox inside WSL2.

  Honest by construction: a phase is PASSED only when its command exited 0. Anything that could not run is BLOCKED or
  SKIPPED with the reason. The overall verdict is VERIFIED only if nothing failed AND nothing required was blocked.
  Nothing in this script, or in the repository, counts as verified until YOU have run it and read the report.

.PARAMETER OllamaModel   A model already pulled into Ollama (for example llama3.2). Required for the live-AI phases.
.PARAMETER OllamaUrl     Defaults to http://127.0.0.1:11434
.PARAMETER WithWsl       Also run the real plugin sandbox verification inside WSL2 (needs WSL2 + Ubuntu; see docs\WINDOWS_VERIFICATION.md).
.PARAMETER WslDistro     WSL distribution name (default: the default distribution).
.PARAMETER SkipProjectSuite  Skip verify-project.ps1 (you already ran it and reports\verification-report.json is current).
.PARAMETER SkipE2E       Skip the Firefox end-to-end run.
.PARAMETER Firefox       Path to firefox.exe if it is not in a standard location.
.PARAMETER GeckoDriver   Path to geckodriver.exe. If omitted, Selenium Manager downloads a matching one (needs internet once).
.PARAMETER DbPassword    The postgres password (default logguardian_dev, which the test suite expects).
#>
[CmdletBinding()]
param(
    [string]$OllamaModel = '',
    [string]$OllamaUrl = 'http://127.0.0.1:11434',
    [switch]$WithWsl,
    [string]$WslDistro = '',
    [switch]$SkipProjectSuite,
    [switch]$SkipE2E,
    [string]$Firefox = '',
    [string]$GeckoDriver = '',
    [string]$DbPassword = 'logguardian_dev'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/_common.ps1')
$root = $script:Root
$out = Join-Path $root 'reports/windows'
$logs = Join-Path $out 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:NO_COLOR = '1'
$env:FORCE_COLOR = '0'

$phases = New-Object System.Collections.ArrayList
function Add-Phase([string]$Name, [string]$Status, [string]$Detail, [string]$Command = '', [string]$Log = '', [bool]$Required = $true) {
    [void]$phases.Add([pscustomobject]@{ phase = $Name; status = $Status; required = $Required; detail = $Detail; command = $Command; log = $Log })
    $line = ('{0,-46} {1,-8} {2}' -f $Name, $Status, $Detail)
    switch ($Status) { 'PASSED' { Write-Ok $line } 'FAILED' { Write-Fail $line } default { Write-Warn $line } }
}

# Runs a native command, tees everything to a log file, returns exit code and text. Never throws on non-zero exit.
function Invoke-Logged([string]$Exe, [string[]]$Arguments, [string]$WorkDir, [string]$LogName) {
    $logPath = Join-Path $logs $LogName
    Push-Location $WorkDir
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $text = (& $Exe @Arguments 2>&1 | ForEach-Object { $_.ToString() }) -join "`n"
        $code = $LASTEXITCODE
    } catch {
        $text = $_.Exception.Message
        $code = 1
    } finally {
        $ErrorActionPreference = $prev
        Pop-Location
    }
    $text = [regex]::Replace($text, ([string][char]27) + '\[[0-9;]*[A-Za-z]', '')
    $text = $text -replace "`0", ''     # wsl.exe can emit UTF-16 fragments
    Set-Content -Path $logPath -Value $text -Encoding UTF8
    if ($null -eq $code) { $code = 0 }
    return @{ Code = $code; Output = $text; Log = ('logs/' + $LogName) }
}
function Last-Match([string]$Text, [string]$Pattern) {
    $m = @(($Text -split "`n") | Where-Object { $_ -match $Pattern })
    if ($m.Count -eq 0) { return '' }
    return $m[$m.Count - 1].Trim()
}

Write-Step 'LogGuardianAI - Windows verification'

# ---- 0. machine facts ----------------------------------------------------------------------------
$facts = [ordered]@{ generated = (Get-Date).ToString('o'); computer = $env:COMPUTERNAME; isWindows = (Test-IsWindows)
    powershell = $PSVersionTable.PSVersion.ToString(); psEdition = [string]$PSVersionTable.PSEdition }
try {
    $osInfo = Get-CimInstance Win32_OperatingSystem
    $facts.os = $osInfo.Caption; $facts.osVersion = $osInfo.Version; $facts.osBuild = $osInfo.BuildNumber; $facts.arch = $osInfo.OSArchitecture
    $facts.ramGB = [math]::Round($osInfo.TotalVisibleMemorySize / 1MB, 1)
    $facts.freeDiskGB = [math]::Round((Get-PSDrive -Name ($root.Substring(0, 1))).Free / 1GB, 1)
    $facts.gpu = @(Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }) -join '; '
} catch { $facts.factsError = $_.Exception.Message }
$isAdmin = $false
try { $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) } catch { }
$facts.elevated = $isAdmin
foreach ($tool in @('python', 'node', 'npm', 'git', 'psql', 'ollama', 'wsl', 'docker', 'tesseract', 'ffmpeg')) {
    $cmd = Get-Command $tool -ErrorAction SilentlyContinue
    if ($cmd) {
        $ver = ''
        try { $ver = (((& $cmd.Source --version 2>&1 | Select-Object -First 1) | Out-String) -replace "`0", '').Trim() } catch { }
        $facts[$tool] = ($ver + ' @ ' + $cmd.Source).Trim()
    } else { $facts[$tool] = 'not found' }
}
$facts | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $out 'machine.json') -Encoding UTF8
if (Test-IsWindows) { Add-Phase 'Machine is Windows' 'PASSED' ("{0} build {1}, {2}, {3} GB RAM" -f $facts.os, $facts.osBuild, $facts.arch, $facts.ramGB) 'Get-CimInstance Win32_OperatingSystem' 'machine.json' }
else { Add-Phase 'Machine is Windows' 'FAILED' 'This script is meant for Windows; results from another OS do NOT count as Windows verification' '' 'machine.json' }

# ---- 1. prerequisites ------------------------------------------------------------------------------
$r = Invoke-Logged 'powershell.exe' @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $root 'check-environment.ps1')) $root 'check-environment.log'
if ($r.Code -eq 0) { Add-Phase 'Prerequisites (check-environment.ps1)' 'PASSED' 'all required items present' '.\check-environment.ps1' $r.Log }
else { Add-Phase 'Prerequisites (check-environment.ps1)' 'FAILED' 'a required item is missing - see the log' '.\check-environment.ps1' $r.Log }

$venvPython = Get-VenvPython
$npm = Get-NpmCommand
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
if (-not $venvPython) {
    Add-Phase 'Python environment' 'BLOCKED' 'backend\.venv missing - run .\setup.ps1 -Dev first'
    $final = 'blocked'
} else {
    $imp = Invoke-Logged $venvPython @('-c', 'import fastapi, sqlalchemy, alembic, pydantic, psycopg2, pytest, httpx, cryptography; print("imports ok")') $backend 'python-imports.log'
    if ($imp.Code -eq 0) { Add-Phase 'Backend dependencies import' 'PASSED' 'fastapi, sqlalchemy, alembic, pydantic, psycopg2, pytest, httpx, cryptography' 'python -c import ...' $imp.Log }
    else { Add-Phase 'Backend dependencies import' 'FAILED' (Last-Match $imp.Output '\S') 'python -c import ...' $imp.Log }
}

# ---- 2. static contrast guard ---------------------------------------------------------------------
$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) {
    $r = Invoke-Logged $node.Source @((Join-Path $frontend 'scripts/check-contrast-classes.mjs')) $frontend 'contrast-guard.log'
    if ($r.Code -eq 0) { Add-Phase 'Contrast guard (white-text controls >= 4.5:1)' 'PASSED' (Last-Match $r.Output '^OK') 'node frontend/scripts/check-contrast-classes.mjs' $r.Log }
    else { Add-Phase 'Contrast guard (white-text controls >= 4.5:1)' 'FAILED' (Last-Match $r.Output 'FAIL') 'node frontend/scripts/check-contrast-classes.mjs' $r.Log }
} else { Add-Phase 'Contrast guard (white-text controls >= 4.5:1)' 'BLOCKED' 'node not found' }

# ---- 2b. PowerShell syntax (the real parser) and secret scan ----------------------------------------
$psErrors = @()
$psFiles = @(Get-ChildItem -Path $root -Recurse -Filter '*.ps1' -File | Where-Object { $_.FullName -notmatch 'node_modules|\\\.venv' })
foreach ($f in $psFiles) {
    $tokens = $null; $errs = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref]$tokens, [ref]$errs)
    foreach ($e in @($errs)) { $psErrors += ('{0}:{1} {2}' -f $f.Name, $e.Extent.StartLineNumber, $e.Message) }
}
if ($psErrors.Count -eq 0) { Add-Phase 'PowerShell scripts parse cleanly' 'PASSED' ("{0} .ps1 files, PowerShell {1}" -f $psFiles.Count, $PSVersionTable.PSVersion) 'System.Management.Automation.Language.Parser' }
else { Add-Phase 'PowerShell scripts parse cleanly' 'FAILED' (($psErrors | Select-Object -First 5) -join ' | ') 'System.Management.Automation.Language.Parser' }

$anyPython = $venvPython
if (-not $anyPython) { $fp = Find-Python 3 12; if ($fp) { $anyPython = $fp.Path } }
if ($anyPython) {
    $r = Invoke-Logged $anyPython @((Join-Path $root 'scripts/scan_secrets.py')) $root 'secret-scan.log'
    if ($r.Code -eq 0) { Add-Phase 'Secret scan (pattern based)' 'PASSED' (Last-Match $r.Output '^OK') 'python scripts/scan_secrets.py' $r.Log }
    else { Add-Phase 'Secret scan (pattern based)' 'FAILED' (Last-Match $r.Output 'FAIL') 'python scripts/scan_secrets.py' $r.Log }
} else { Add-Phase 'Secret scan (pattern based)' 'BLOCKED' 'no Python available' }

# ---- 3. project suite -----------------------------------------------------------------------------
if ($SkipProjectSuite) {
    Add-Phase 'Project suite (verify-project.ps1)' 'SKIPPED' 'skipped by -SkipProjectSuite; database, migrations, pytest, vitest, lint and build are NOT covered by this run'
} elseif (-not $venvPython) {
    Add-Phase 'Project suite (verify-project.ps1)' 'BLOCKED' 'Python environment not set up'
} else {
    if ($OllamaModel) { $env:LG_LIVE_OLLAMA_URL = $OllamaUrl; $env:LG_LIVE_OLLAMA_MODEL = $OllamaModel }
    $hostExe = (Get-Process -Id $PID).Path
    $r = Invoke-Logged $hostExe @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $root 'verify-project.ps1')) $root 'verify-project.log'
    $rep = Join-Path $root 'reports/verification-report.json'
    if (Test-Path $rep) {
        Copy-Item $rep (Join-Path $out 'verification-report.json') -Force
        Copy-Item (Join-Path $root 'reports/verification-report.md') (Join-Path $out 'verification-report.md') -Force -ErrorAction SilentlyContinue
        $inner = Get-Content $rep -Raw | ConvertFrom-Json
        foreach ($s in @($inner.results)) {
            Add-Phase ('suite: ' + $s.step) $s.status $s.detail $s.command 'logs/verify-project.log' $true
        }
    } else { Add-Phase 'Project suite (verify-project.ps1)' 'FAILED' 'no report was produced - see the log' '.\verify-project.ps1' $r.Log }
}

# ---- 4. start/stop lifecycle ----------------------------------------------------------------------
if (-not $venvPython) { Add-Phase 'Lifecycle: start, stop, restart, no leaks' 'BLOCKED' 'Python environment not set up' }
else {
    $problems = @()
    for ($cycle = 1; $cycle -le 2; $cycle++) {
        try {
            & (Join-Path $root 'run.ps1') | Out-Null
            if ($LASTEXITCODE -ne 0) { $problems += "cycle ${cycle}: run.ps1 exit $LASTEXITCODE"; continue }
            $h = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health/ready' -UseBasicParsing -TimeoutSec 15
            if ($h.StatusCode -ne 200) { $problems += "cycle ${cycle}: ready=$($h.StatusCode)" }
            $pidFile = Get-PidFile
            $pids = @()
            if (Test-Path $pidFile) { $pids = @((Get-Content $pidFile -Raw | ConvertFrom-Json) | ForEach-Object { $_.pid }) }
            & (Join-Path $root 'stop.ps1') | Out-Null
            Start-Sleep -Seconds 2
            foreach ($p in @(8000, 5173)) { if (Test-TcpPort '127.0.0.1' $p 500) { $problems += "cycle ${cycle}: port $p still listening after stop.ps1" } }
            foreach ($id in $pids) { if ($id -and (Test-ProcessAlive ([int]$id))) { $problems += "cycle ${cycle}: process $id still alive after stop.ps1" } }
        } catch { $problems += "cycle ${cycle}: " + $_.Exception.Message }
        finally { try { & (Join-Path $root 'stop.ps1') | Out-Null } catch { } }
    }
    if ($problems.Count -eq 0) { Add-Phase 'Lifecycle: start, stop, restart, no leaks' 'PASSED' 'two start/ready/stop cycles; ports 8000 and 5173 released; recorded processes gone' '.\run.ps1 / .\stop.ps1 x2' }
    else { Add-Phase 'Lifecycle: start, stop, restart, no leaks' 'FAILED' ($problems -join '; ') '.\run.ps1 / .\stop.ps1 x2' }
}

# ---- 5. real Ollama (direct) ----------------------------------------------------------------------
if (-not $OllamaModel) {
    Add-Phase 'Ollama: real server and model' 'BLOCKED' 'no -OllamaModel given; live AI is NOT verified by this run'
} elseif (-not $venvPython) {
    Add-Phase 'Ollama: real server and model' 'BLOCKED' 'Python environment not set up'
} else {
    $r = Invoke-Logged $venvPython @((Join-Path $root 'scripts/verify_ollama.py'), '--url', $OllamaUrl, '--model', $OllamaModel, '--report', (Join-Path $out 'ollama-report.json')) $root 'ollama.log'
    if ($r.Code -eq 0) { Add-Phase 'Ollama: real server and model' 'PASSED' ((Last-Match $r.Output 'steps') + " (model $OllamaModel; read the replies in the log yourself)") 'python scripts/verify_ollama.py' $r.Log }
    else { Add-Phase 'Ollama: real server and model' 'FAILED' (Last-Match $r.Output 'FAILED') 'python scripts/verify_ollama.py' $r.Log }
}

# ---- 6. real Firefox end-to-end -------------------------------------------------------------------
if ($SkipE2E) {
    Add-Phase 'E2E: real Firefox through the whole app' 'SKIPPED' 'skipped by -SkipE2E; browser-level behaviour is NOT covered by this run'
} elseif (-not $venvPython) {
    Add-Phase 'E2E: real Firefox through the whole app' 'BLOCKED' 'Python environment not set up'
} elseif (-not (Test-Path (Join-Path $frontend 'dist/index.html'))) {
    Add-Phase 'E2E: real Firefox through the whole app' 'BLOCKED' 'frontend\dist missing - run: cd frontend; npm run build (the project suite does this)'
} else {
    $sel = Invoke-Logged $venvPython @('-m', 'pip', 'install', '--quiet', '-r', (Join-Path $root 'e2e/requirements-e2e.txt')) $root 'e2e-pip.log'
    if ($sel.Code -ne 0) { Add-Phase 'E2E: real Firefox through the whole app' 'BLOCKED' 'could not install selenium (needs internet once) - see the log' 'pip install -r e2e/requirements-e2e.txt' $sel.Log }
    else {
        $e2eArgs = @((Join-Path $root 'e2e/run_e2e.py'), '--db-password', $DbPassword, '--report', (Join-Path $out 'e2e-report.json'))
        if ($Firefox) { $e2eArgs += @('--firefox', $Firefox) }
        if ($GeckoDriver) { $e2eArgs += @('--geckodriver', $GeckoDriver) }
        if ($OllamaModel) { $e2eArgs += @('--ollama-model', $OllamaModel, '--ollama-url', $OllamaUrl) }
        $r = Invoke-Logged $venvPython $e2eArgs $root 'e2e.log'
        $ej = Join-Path $out 'e2e-report.json'
        if (Test-Path $ej) {
            $e = Get-Content $ej -Raw | ConvertFrom-Json
            $all = @($e.results)
            $np = @($all | Where-Object { $_.status -eq 'PASSED' }).Count
            $nf = @($all | Where-Object { $_.status -eq 'FAILED' }).Count
            $nw = @($all | Where-Object { $_.status -eq 'WARNING' }).Count
            $ffv = ''
            if ($e.meta -and $e.meta.firefox) { $ffv = ' Firefox ' + $e.meta.firefox }
            $detail = "$np passed, $nf failed, $nw warning of $($all.Count) steps;$ffv"
            if ($r.Code -eq 0 -and $nf -eq 0) { Add-Phase 'E2E: real Firefox through the whole app' 'PASSED' $detail 'python e2e/run_e2e.py' $r.Log }
            else {
                $firstFail = @($all | Where-Object { $_.status -eq 'FAILED' } | Select-Object -First 3 | ForEach-Object { $_.name + ': ' + $_.detail }) -join ' | '
                Add-Phase 'E2E: real Firefox through the whole app' 'FAILED' ($detail + ' ' + $firstFail) 'python e2e/run_e2e.py' $r.Log
            }
        } else { Add-Phase 'E2E: real Firefox through the whole app' 'FAILED' ('no report written: ' + (Last-Match $r.Output '\S')) 'python e2e/run_e2e.py' $r.Log }
    }
}

# ---- 7. real plugin sandbox in WSL2 (optional) ----------------------------------------------------
if (-not $WithWsl) {
    Add-Phase 'Plugin sandbox (WSL2 / Linux)' 'SKIPPED' 'not requested; native Windows cannot run the sandbox by design. Use -WithWsl, or run scripts/verify_wsl_sandbox.sh yourself' '' '' $false
} elseif (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Add-Phase 'Plugin sandbox (WSL2 / Linux)' 'BLOCKED' 'wsl.exe not found; install WSL2 (wsl --install -d Ubuntu-24.04)' '' '' $false
} else {
    $wslArgs = @()
    if ($WslDistro) { $wslArgs += @('-d', $WslDistro) }
    $winScript = (Join-Path $root 'scripts/verify_wsl_sandbox.sh')
    $linuxScript = ((& wsl.exe @wslArgs wslpath -a ($winScript -replace '\\', '/')) | Out-String).Trim()
    if (-not $linuxScript) { Add-Phase 'Plugin sandbox (WSL2 / Linux)' 'BLOCKED' 'could not translate the project path for WSL' '' '' $false }
    else {
        $r = Invoke-Logged 'wsl.exe' ($wslArgs + @('--', 'bash', $linuxScript)) $root 'wsl-sandbox.log'
        if ($r.Code -eq 0) { Add-Phase 'Plugin sandbox (WSL2 / Linux)' 'PASSED' (Last-Match $r.Output 'RESULT') 'wsl bash scripts/verify_wsl_sandbox.sh' $r.Log $false }
        elseif ($r.Code -eq 3) { Add-Phase 'Plugin sandbox (WSL2 / Linux)' 'BLOCKED' ((Last-Match $r.Output 'BLOCKED') + ' - see the log for the exact command to run') 'wsl bash scripts/verify_wsl_sandbox.sh' $r.Log $true }
        else { Add-Phase 'Plugin sandbox (WSL2 / Linux)' 'FAILED' (Last-Match $r.Output 'RESULT|FAIL|ERROR') 'wsl bash scripts/verify_wsl_sandbox.sh' $r.Log $false }
    }
}

# ---- verdict --------------------------------------------------------------------------------------
$nPass = @($phases | Where-Object { $_.status -eq 'PASSED' }).Count
$nFail = @($phases | Where-Object { $_.status -eq 'FAILED' }).Count
$nBlock = @($phases | Where-Object { $_.status -eq 'BLOCKED' -and $_.required }).Count
$nSkip = @($phases | Where-Object { $_.status -eq 'SKIPPED' -or ($_.status -eq 'BLOCKED' -and -not $_.required) }).Count
if ($nFail -gt 0) { $verdict = 'NOT VERIFIED - failures present' }
elseif ($nBlock -gt 0) { $verdict = 'NOT VERIFIED - required phases were blocked' }
elseif ($nSkip -gt 0) { $verdict = 'PARTIALLY VERIFIED - every phase that ran passed, but some phases did not run (listed below)' }
else { $verdict = 'VERIFIED on this machine - every phase ran and passed (still read the Ollama replies and the sign-off checklist)' }

$md = @()
$md += '# LogGuardianAI - Windows verification report'
$md += ''
$md += "Generated: $($facts.generated)  |  $($facts.os) build $($facts.osBuild)  |  PowerShell $($facts.powershell)  |  RAM $($facts.ramGB) GB"
$md += ''
$md += "## Verdict: $verdict"
$md += ''
$md += "$nPass passed, $nFail failed, $nBlock required blocked, $nSkip skipped/optional."
$md += ''
$md += '| Phase | Status | Detail | Log |'
$md += '|---|---|---|---|'
foreach ($p in $phases) { $md += ('| {0} | {1} | {2} | {3} |' -f $p.phase, $p.status, (($p.detail -replace '\|', '/') -replace "`r?`n", ' '), $p.log) }
$notRun = @($phases | Where-Object { $_.status -ne 'PASSED' })
$md += ''
if ($notRun.Count -gt 0) {
    $md += '## NOT verified by this run'
    foreach ($p in $notRun) { $md += ('- {0} ({1}): {2}' -f $p.phase, $p.status, $p.detail) }
    $md += ''
}
$md += '## Still requires a human'
$md += '- Read logs\ollama.log and the assistant replies in logs\e2e.log: this script proves the model answers, not that the answers are good.'
$md += '- Complete the sign-off checklist in docs\WINDOWS_VERIFICATION.md (visual check of a few pages, light/dark theme).'
$md -join "`n" | Set-Content -Path (Join-Path $out 'WINDOWS_VERIFICATION_REPORT.md') -Encoding UTF8
@{ verdict = $verdict; passed = $nPass; failed = $nFail; requiredBlocked = $nBlock; skipped = $nSkip; machine = $facts; phases = @($phases) } |
    ConvertTo-Json -Depth 6 | Set-Content -Path (Join-Path $out 'windows-verification.json') -Encoding UTF8

# Evidence bundle: reports and logs only. backend\.env is never included.
$bundle = Join-Path $out ('evidence-' + (Get-Date).ToString('yyyyMMdd-HHmmss') + '.zip')
try {
    $items = @(Get-ChildItem -Path $out -Force | Where-Object { $_.Extension -ne '.zip' } | ForEach-Object { $_.FullName })
    Compress-Archive -Path $items -DestinationPath $bundle -Force
} catch { Write-Warn ('Could not create the evidence zip: ' + $_.Exception.Message) }

Write-Host ''
Write-Host "Verdict: $verdict" -ForegroundColor $(if ($nFail -gt 0 -or $nBlock -gt 0) { 'Red' } elseif ($nSkip -gt 0) { 'Yellow' } else { 'Green' })
Write-Host "Report:   reports\windows\WINDOWS_VERIFICATION_REPORT.md"
Write-Host "Evidence: $bundle  (check logs for anything private before sharing)"
if ($nFail -gt 0 -or $nBlock -gt 0) { exit 1 }
exit 0
