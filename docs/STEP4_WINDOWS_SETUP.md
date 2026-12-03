# Step 4 Windows 11 Setup and Verification

## Prerequisites

- Windows 11, Python 3.12 (matches the supported plugin runtime), Node.js version supported by the frontend lockfile, and PostgreSQL.
- Use a dedicated PostgreSQL database for tests. The backend test suite's `tests/conftest.py` targets `logguardian_test`; do not point it at production.
- Install Tesseract/Docker only if you use the corresponding existing LogGuardianAI features. Step 4 itself adds no paid service.

## Backend

Open PowerShell in the extracted project:

```powershell
cd .\backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Edit `.env` with a strong random `JWT_SECRET`, `AI_KEY_ENCRYPTION_SECRET`, and a PostgreSQL `DATABASE_URL`. Configure the existing plugin runtime trust store, revocation source and verified isolation backend according to `PLUGIN_RUNTIME_ARCHITECTURE.md`. Do not enable production until the runtime isolation checks pass.

Apply schema migrations:

```powershell
alembic upgrade head
```

Run the Step 4 local manifest and tool-input checks:

```powershell
python -m app.plugins.cli lint-v2 .\examples\agent-tool-plugin\manifest.json
python -m app.plugins.cli agent-test .\examples\agent-tool-plugin\manifest.json summarize_incident .\examples\agent-tool-plugin\sample-input.json
```

Run all backend regression and security tests against the configured dedicated test database:

```powershell
pytest -q
```

Start the API using the project's existing startup instructions:

```powershell
uvicorn app.main:app --reload
```

## Frontend

In a second PowerShell window:

```powershell
cd .\frontend
npm ci
npm test
npm run lint
npm run build
npm run dev
```

Sign in as an organization administrator and open `/agent-tools`. Register only tools from enabled, verified installed plugins. Issue an agent principal and securely inject its one-time token into the agent process.

## Full verification script

From the project root, after configuring PostgreSQL and `.env`:

```powershell
.\scripts\verify_step4.ps1
```

The script intentionally fails on the first failed command. Review `STEP4_TEST_REPORT.md` and `STEP4_KNOWN_LIMITATIONS.md`; do not treat unavailable database, sandbox, or frontend tests as passing.
