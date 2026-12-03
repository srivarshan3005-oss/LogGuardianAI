<#
.SYNOPSIS  One-time (and safe to repeat) setup: env files, database, Python venv, migrations, frontend packages.
.PARAMETER Dev            Also install test/dev Python dependencies (needed for verify-project.ps1).
.PARAMETER SkipFrontend   Skip npm ci.
.PARAMETER SkipDatabase   Skip database creation and migrations (e.g. no PostgreSQL yet).
.PARAMETER WithVoice      Also install the free local voice engines: Whisper (speech-to-text) and Piper (text-to-speech).
                          Downloads about 200 MB from GitHub releases, each file verified against a pinned SHA-256.
.PARAMETER WithSiteBuilder Also install the pinned Vite + React toolchain for the Website Builder's real build step
                          (npm ci --ignore-scripts into backend\data\site_toolchain).
#>
[CmdletBinding()]
param([switch]$Dev, [switch]$SkipFrontend, [switch]$SkipDatabase, [switch]$WithVoice, [switch]$WithSiteBuilder)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/_common.ps1')
$root = $script:Root

Write-Step '1/6 Checking prerequisites'
if ($SkipDatabase) { Write-Warn 'Skipping the database requirement (-SkipDatabase); the environment check may still report PostgreSQL.' }
& (Join-Path $root 'check-environment.ps1') -Quiet
if ($LASTEXITCODE -ne 0 -and -not $SkipDatabase) {
    & (Join-Path $root 'check-environment.ps1')
    throw 'Prerequisites are missing. Fix the items above and re-run setup.ps1.'
}
$py = Find-Python 3 12
if (-not $py) { throw 'Python 3.12+ not found. Run check-environment.ps1 for instructions.' }

Write-Step '2/6 Creating .env files with generated secrets'
Invoke-Checked $py.Path @((Join-Path $root 'scripts/generate_env.py'))

Write-Step '3/6 Python virtual environment and dependencies'
$venvPython = Get-VenvPython
if (-not $venvPython) {
    Invoke-Checked $py.Path @('-m', 'venv', (Join-Path $root 'backend/.venv'))
    $venvPython = Get-VenvPython
}
Invoke-Checked $venvPython @('-m', 'pip', 'install', '--upgrade', 'pip')
Invoke-Checked $venvPython @('-m', 'pip', 'install', '-r', (Join-Path $root 'backend/requirements.txt'))
if ($Dev) { Invoke-Checked $venvPython @('-m', 'pip', 'install', '-r', (Join-Path $root 'backend/requirements-dev.txt')) }
Write-Ok 'Backend dependencies installed.'

if (-not $SkipDatabase) {
    Write-Step '4/6 Creating the database if missing'
    Invoke-Checked $venvPython @((Join-Path $root 'scripts/ensure_database.py'))
    Write-Step '5/6 Running database migrations'
    Push-Location (Join-Path $root 'backend')
    try { Invoke-Checked $venvPython @('-m', 'alembic', 'upgrade', 'head') } finally { Pop-Location }
    Write-Ok 'Database is at the latest migration.'

    Write-Step '5b/6 Creating the first administrator (explicit, protected bootstrap)'
    # The app never creates an admin implicitly outside development demo seeding. This runs the documented
    # backend/scripts/bootstrap_admin.py for this one process only, with the password passed through the
    # process environment (never on a command line, never printed). It refuses if any user already exists.
    $adminPw = Get-EnvValue 'INITIAL_ADMIN_PASSWORD'
    if (-not $adminPw -or $adminPw -like 'REPLACE_WITH*') {
        Write-Warn 'INITIAL_ADMIN_PASSWORD is not set in backend/.env; skipping admin bootstrap. Create the first admin manually (see docs/DEPLOYMENT.md).'
    } else {
        $env:ENVIRONMENT = 'production'; $env:ADMIN_BOOTSTRAP_PASSWORD = $adminPw
        Push-Location (Join-Path $root 'backend')
        try { & $venvPython 'scripts/bootstrap_admin.py'; $code = $LASTEXITCODE }
        finally { Pop-Location; Remove-Item Env:/ENVIRONMENT -ErrorAction SilentlyContinue; Remove-Item Env:/ADMIN_BOOTSTRAP_PASSWORD -ErrorAction SilentlyContinue }
        switch ($code) {
            0 { Write-Ok 'Administrator created. Username/password are INITIAL_ADMIN_USERNAME / INITIAL_ADMIN_PASSWORD in backend/.env.' }
            3 { Write-Ok 'Users already exist; admin bootstrap skipped. Existing accounts and passwords are unchanged.' }
            2 { Write-Warn 'Admin bootstrap rejected the password (needs 12+ characters with upper, lower and a digit). Edit INITIAL_ADMIN_PASSWORD in backend/.env and re-run setup.ps1.' }
            default { throw "Administrator bootstrap failed (exit $code)." }
        }
    }
} else { Write-Warn 'Steps 4-5 skipped (-SkipDatabase). Run setup.ps1 again once PostgreSQL is running.' }

if (-not $SkipFrontend) {
    Write-Step '6/6 Installing frontend packages'
    $npm = Get-NpmCommand
    if (-not $npm) { throw 'npm not found. Install Node.js 20+.' }
    Push-Location (Join-Path $root 'frontend')
    try { Invoke-Checked $npm @('ci', '--no-audit', '--no-fund') } finally { Pop-Location }
    Write-Ok 'Frontend packages installed.'
} else { Write-Warn 'Step 6 skipped (-SkipFrontend).' }

if ($WithVoice) {
    Write-Step 'Optional: local voice engines (Whisper + Piper)'
    Invoke-Checked $venvPython @('-m', 'pip', 'install', '-r', (Join-Path $root 'backend/requirements-voice.txt'))
    Push-Location (Join-Path $root 'backend')
    try { Invoke-Checked $venvPython @('scripts/install_local_voice.py') } finally { Pop-Location }
    Write-Ok 'Local voice installed (backend\data\voice). Speech stays on this machine.'
}
if ($WithSiteBuilder) {
    Write-Step 'Optional: Website Builder build toolchain (Vite + React)'
    Push-Location (Join-Path $root 'backend')
    try { Invoke-Checked $venvPython @('scripts/install_site_toolchain.py') } finally { Pop-Location }
    Write-Ok 'Build toolchain installed (backend\data\site_toolchain).'
}

Write-Host ""
Write-Ok 'Setup complete. Next: .\run.ps1   (first admin login is in backend\.env: INITIAL_ADMIN_USERNAME / INITIAL_ADMIN_PASSWORD)'
Write-Host 'Optional AI: install Ollama, run "ollama pull llama3.2", set OLLAMA_ENABLED=true in backend\.env.'
if (-not $WithVoice) { Write-Host 'Optional voice: .\setup.ps1 -WithVoice   (local Whisper + Piper, no cloud).' }
if (-not $WithSiteBuilder) { Write-Host 'Optional site builds: .\setup.ps1 -WithSiteBuilder   (Vite + React toolchain).' }
