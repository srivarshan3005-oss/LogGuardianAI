<#
.SYNOPSIS  Checks that this machine can run LogGuardianAI. Changes nothing.
.DESCRIPTION
  REQUIRED items must pass for setup/run to work. OPTIONAL items only unlock extra capabilities
  and are reported honestly (e.g. no Ollama = the AI assistant reports "unavailable", it never fakes answers).
  Exit code: 0 = all required items OK, 1 = at least one required item missing.
#>
[CmdletBinding()]
param([switch]$Quiet)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/_common.ps1')

$results = New-Object System.Collections.ArrayList
function Add-Result([string]$Name, [bool]$Required, [string]$Status, [string]$Detail, [string]$Fix = '') {
    [void]$results.Add([pscustomobject]@{ Name = $Name; Required = $Required; Status = $Status; Detail = $Detail; Fix = $Fix })
}

# --- Python ---------------------------------------------------------------------------------
$py = Find-Python 3 12
if ($py) { Add-Result 'Python 3.12+' $true 'OK' "$($py.Version) at $($py.Path)" }
else { Add-Result 'Python 3.12+' $true 'MISSING' 'No Python 3.12 or newer on PATH' 'Install Python 3.12 from https://www.python.org/downloads/ and tick "Add python.exe to PATH". The Microsoft Store stub does not count.' }

# --- Node / npm -----------------------------------------------------------------------------
$node = Get-Command node -ErrorAction SilentlyContinue
if ($node) {
    $v = (& $node.Source --version | Out-String).Trim()
    $major = 0
    if ($v -match '^v(\d+)\.') { $major = [int]$Matches[1] }
    $minor = 0
    if ($v -match '^v\d+\.(\d+)\.') { $minor = [int]$Matches[1] }
    # Vite 8 (frontend build and the Website Builder toolchain) needs Node 20.19+ or 22.12+.
    $okNode = ($major -ge 23) -or ($major -eq 22 -and $minor -ge 12) -or ($major -eq 20 -and $minor -ge 19)
    if ($okNode) { Add-Result 'Node.js 20.19+ / 22.12+' $true 'OK' "$v at $($node.Source)" }
    else { Add-Result 'Node.js 20.19+ / 22.12+' $true 'MISSING' "Found $v; Vite 8 needs 20.19+ or 22.12+" 'Install the current LTS from https://nodejs.org/' }
} else { Add-Result 'Node.js 20+' $true 'MISSING' 'node not found on PATH' 'Install the current LTS from https://nodejs.org/' }
$npm = Get-NpmCommand
if ($npm) { Add-Result 'npm' $true 'OK' $npm } else { Add-Result 'npm' $true 'MISSING' 'npm not found' 'Reinstall Node.js (npm is bundled).' }

# --- PostgreSQL -----------------------------------------------------------------------------
$ep = Get-DatabaseEndpoint
if ($ep) {
    if (Test-TcpPort $ep.Host $ep.Port) { Add-Result 'PostgreSQL reachable' $true 'OK' "$($ep.Host):$($ep.Port) accepts connections" }
    else { Add-Result 'PostgreSQL reachable' $true 'MISSING' "Nothing is listening on $($ep.Host):$($ep.Port)" 'Install PostgreSQL 16 (https://www.postgresql.org/download/windows/), start the "postgresql-x64-16" service, and make DATABASE_URL in backend\.env match your postgres password. SQLite is not supported for production use.' }
} else { Add-Result 'PostgreSQL reachable' $true 'MISSING' 'DATABASE_URL not found in backend\.env or backend\.env.example' 'Run setup.ps1 to create backend\.env.' }

# --- Ports ----------------------------------------------------------------------------------
$pidFile = Get-PidFile
foreach ($p in @(8000, 5173)) {
    if (Test-TcpPort '127.0.0.1' $p 500) {
        if (Test-Path $pidFile) { Add-Result "Port $p" $false 'WARN' 'In use (probably LogGuardianAI already running; use stop.ps1)' }
        else { Add-Result "Port $p" $true 'MISSING' 'Already in use by another program' "Stop whatever uses port $p, or it will conflict with LogGuardianAI (the frontend CORS origin is fixed to 5173)." }
    } else { Add-Result "Port $p free" $true 'OK' 'Available' }
}

# --- Optional capabilities ------------------------------------------------------------------
$ollamaUrl = Get-EnvValue 'OLLAMA_BASE_URL'
if (-not $ollamaUrl) { $ollamaUrl = 'http://localhost:11434' }
try {
    $r = Invoke-WebRequest -Uri ($ollamaUrl.TrimEnd('/') + '/api/tags') -UseBasicParsing -TimeoutSec 3
    $n = @(($r.Content | ConvertFrom-Json).models).Count
    if ($n -gt 0) { Add-Result 'Ollama (local AI)' $false 'OK' "$ollamaUrl reachable, $n model(s) installed" }
    else { Add-Result 'Ollama (local AI)' $false 'WARN' "$ollamaUrl reachable but no models installed" 'Run: ollama pull llama3.2   (about 2 GB; needs roughly 8 GB RAM)' }
} catch { Add-Result 'Ollama (local AI)' $false 'WARN' "Not reachable at $ollamaUrl - the AI assistant will report 'unavailable'" 'Install from https://ollama.com/download, run: ollama pull llama3.2, then set OLLAMA_ENABLED=true in backend\.env' }
if ((Get-EnvValue 'OLLAMA_ENABLED') -ne 'true') { Add-Result 'OLLAMA_ENABLED' $false 'WARN' 'Local provider is disabled in backend\.env (default)' 'Set OLLAMA_ENABLED=true after installing Ollama.' }

if (Get-Command tesseract -ErrorAction SilentlyContinue) { Add-Result 'Tesseract OCR' $false 'OK' 'Found - image/scan text extraction available' }
else { Add-Result 'Tesseract OCR' $false 'WARN' 'Not found - OCR of images/scanned PDFs is unavailable (the app says so; it does not fake OCR)' 'Install from https://github.com/UB-Mannheim/tesseract/wiki and add it to PATH.' }

if (Test-IsWindows) {
    Add-Result 'Plugin sandbox' $false 'WARN' 'Not available on native Windows (it uses Linux namespaces + seccomp). Plugin execution is blocked, never run unsandboxed.' 'Run LogGuardianAI inside WSL2 (Ubuntu) to execute plugins.'
} else {
    Add-Result 'Plugin sandbox' $false 'OK' 'Linux: namespace sandbox; the runtime verifies isolation on this machine before running any plugin (GET /api/v1/plugin-runtime/status)'
}
if (Get-Command docker -ErrorAction SilentlyContinue) { Add-Result 'Docker (project check execution)' $false 'OK' 'docker found' }
else { Add-Result 'Docker (project check execution)' $false 'WARN' 'Not found - running a coding project''s checks is blocked rather than run on the host' 'Install Docker Desktop (WSL2 backend) if you need it.' }

# --- Local voice and site builder (optional, free, offline) ---------------------------------
$voiceDir = Join-Path $script:Root 'backend/data/voice'
$piperName = if (Test-IsWindows) { 'piper.exe' } else { 'piper' }
$hasWhisper = @(Get-ChildItem -Path (Join-Path $voiceDir 'sherpa-onnx-whisper-tiny.en') -Filter '*-encoder*.onnx' -ErrorAction SilentlyContinue).Count -gt 0
$hasPiper = Test-Path (Join-Path (Join-Path $voiceDir 'piper') $piperName)
if ($hasWhisper -and $hasPiper) { Add-Result 'Local voice (Whisper + Piper)' $false 'OK' 'Installed - speech stays on this machine' }
else { Add-Result 'Local voice (Whisper + Piper)' $false 'WARN' 'Not installed - voice input falls back to your configured provider, or is unavailable (never faked)' 'Run: .\setup.ps1 -WithVoice' }
if (Get-Command ffmpeg -ErrorAction SilentlyContinue) { Add-Result 'FFmpeg (browser WebM/MP3 audio)' $false 'OK' 'Found' }
else { Add-Result 'FFmpeg (browser WebM/MP3 audio)' $false 'WARN' 'Not found - microphone recordings (WebM) cannot be decoded; WAV upload still works' 'Install from https://ffmpeg.org/download.html and add it to PATH.' }
if (Test-Path (Join-Path $script:Root 'backend/data/site_toolchain/node_modules/vite/bin/vite.js')) { Add-Result 'Website Builder Vite toolchain' $false 'OK' 'Installed' }
else { Add-Result 'Website Builder Vite toolchain' $false 'WARN' 'Not installed - only the static-template generator is available' 'Run: .\setup.ps1 -WithSiteBuilder' }

if (Test-IsWindows) {
    try {
        $gb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
        if ($gb -ge 8) { Add-Result 'RAM' $false 'OK' "$gb GB (enough for small 3B-class local models)" }
        else { Add-Result 'RAM' $false 'WARN' "$gb GB - local LLMs will be slow or fail to load" 'Use a smaller model or add RAM.' }
    } catch { }
}

# --- Report ---------------------------------------------------------------------------------
if (-not $Quiet) {
    Write-Step 'LogGuardianAI environment check'
    foreach ($r in $results) {
        $tag = if ($r.Required) { 'required' } else { 'optional' }
        $line = "{0,-42} [{1}] {2}" -f $r.Name, $tag, $r.Detail
        switch ($r.Status) { 'OK' { Write-Ok $line } 'WARN' { Write-Warn $line } default { Write-Fail $line } }
        if ($r.Fix -and $r.Status -ne 'OK') { Write-Host "         -> $($r.Fix)" -ForegroundColor DarkGray }
    }
}
$missing = @($results | Where-Object { $_.Required -and $_.Status -ne 'OK' })
if ($missing.Count -gt 0) {
    if (-not $Quiet) { Write-Host ""; Write-Fail "$($missing.Count) required item(s) missing. Fix them and run again." }
    exit 1
}
if (-not $Quiet) { Write-Host ""; Write-Ok 'All required items are present.' }
exit 0
