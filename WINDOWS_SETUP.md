# Windows 11 quick start (scripts)

Prerequisites: Python **3.12+**, Node.js **20+**, PostgreSQL **16** running locally (user `postgres`; match the password in `backend\.env`'s `DATABASE_URL`). Docker Desktop, Ollama and Tesseract are optional.

```powershell
Set-ExecutionPolicy -Scope Process Bypass   # allow the scripts for this window only
.\check-environment.ps1      # read-only: shows what is missing and how to fix it
.\setup.ps1                  # env files, database, venv, migrations, first admin, npm ci   (add -Dev for tests)
.\run.ps1                    # starts backend :8000 and frontend :5173, waits until healthy
.\verify-project.ps1         # runs migrations/pytest/lint/vitest/build/live smoke test -> reports\verification-report.md
.\stop.ps1
```
Sign in at http://localhost:5173 with `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` from `backend\.env`.
`verify-project.ps1` needs a PostgreSQL superuser `postgres` / `logguardian_dev` for its throwaway test databases (see `backend\tests\conftest.py`).

**Verification status:** these scripts were executed under PowerShell 7 on Linux (clean copy: setup, run, health, login, stop). They have **not** been run on Windows 11 / Windows PowerShell 5.1 by the author of this change; please run `.\verify-project.ps1` and report any failure.
Sandboxed plugin execution and project check execution require Docker; without it the app refuses them rather than running code on the host.

---
# Legacy manual steps

# Windows Setup
Install Docker Desktop with Compose v2, then use PowerShell in the extracted project directory. Generate environment files with `python scripts/generate_env.py` (Python 3.12+ required), review `.env`, and start using `docker compose up --build -d`. Verify with `docker compose ps` and `Invoke-WebRequest http://localhost:8000/api/health/ready`. For non-Docker setup, install PostgreSQL 16+, Python 3.12+, Node 20+, follow README manual backend/frontend sections, and run backend/frontend in separate terminals. Never paste secrets into chat or source control.


## Plugin runtime on Windows 11 (optional)

Linux namespaces are not available natively. Run the backend in **WSL2** (free) and follow `LINUX_SETUP.md`. This combination has **not**
been tested by the project authors (BLOCKED in the development environment). Without it the plugin runtime reports BLOCKED and plugins
never run on the Windows host. Docker Desktop is not used or required.
