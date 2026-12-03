$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $Root "backend")
try {
    Write-Host "[1/6] Python syntax"
    python -m compileall -q app tests
    Write-Host "[2/6] Manifest v2 lint"
    python -m app.plugins.cli lint-v2 .\examples\agent-tool-plugin\manifest.json
    Write-Host "[3/6] Offline tool contract harness"
    python -m app.plugins.cli agent-test .\examples\agent-tool-plugin\manifest.json summarize_incident .\examples\agent-tool-plugin\sample-input.json
    Write-Host "[4/6] Backend regression and security tests (requires configured PostgreSQL test DB)"
    pytest -q
    Write-Host "[5/6] Database migrations (requires configured DATABASE_URL)"
    alembic upgrade head
}
finally { Pop-Location }
Push-Location (Join-Path $Root "frontend")
try {
    Write-Host "[6/6] Frontend tests, lint and production build"
    npm ci
    npm test
    npm run lint
    npm run build
}
finally { Pop-Location }
Write-Host "Step 4 verification commands completed successfully."
