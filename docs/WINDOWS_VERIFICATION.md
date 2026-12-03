# Windows 11 verification procedure

Goal: prove, on a real Windows 11 machine, that the **whole application** works: installation, PostgreSQL, migrations, every
backend and frontend test, the production build, start/stop scripts, a real Firefox driving every page and workflow, a real
Ollama model, and (through WSL2) the real plugin sandbox.

**Ground rule: nothing in this repository counts as Windows-, browser-, database- or live-AI-verified until you have run this
procedure and read the report it writes.** Earlier reports (including `reports/e2e-report.json`) came from another machine.

Time: about 60-90 minutes the first time (downloads dominate). Disk: about 10 GB. RAM: 8 GB minimum for a 3B model.

## What runs where

| Layer | Where it runs | Why |
|---|---|---|
| App, PostgreSQL, migrations, pytest, vitest, build, scripts, Firefox E2E, Ollama | **Native Windows 11** | this is what you ship to Windows users |
| Plugin sandbox (Linux namespaces + seccomp) | **WSL2 Ubuntu 24.04** on the same machine | it cannot run on native Windows *by design*: the app reports "unavailable" and never runs plugins unsandboxed. WSL2 is a real Linux kernel, so the real sandbox can be verified there |

On native Windows the sandbox tests **skip** (the report shows a skipped count). That is expected and is exactly why the
WSL2 leg exists. Do not treat those skips as passes.

---

## Step 1 - Prepare the folder (2 min)

```powershell
# Use a SHORT path, NOT inside OneDrive/Desktop/Documents (OneDrive locks node_modules files and breaks npm).
New-Item -ItemType Directory -Force C:\LogGuardianAI | Out-Null
Expand-Archive -Path "$HOME\Downloads\LogGuardianAI-ULTIMATE-COMPLETE-patched.zip" -DestinationPath C:\LogGuardianAI -Force
Set-Location C:\LogGuardianAI

# Files extracted from a downloaded zip carry a "downloaded from the internet" mark that blocks scripts under RemoteSigned.
Get-ChildItem -Recurse -File | Unblock-File

# Allow scripts for THIS window only (nothing is changed permanently).
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
```

Open **Windows PowerShell** or **PowerShell 7**; both are supported. Use a normal (non-administrator) window except where
a step says otherwise.

## Step 2 - Install prerequisites (10-20 min)

Run in an **administrator** PowerShell (winget needs it for some installers). If winget cannot find an ID, run
`winget search <name>` and use the ID it shows.

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id OpenJS.NodeJS.LTS          # Node 20.19+ / 22.12+ / 24 all satisfy Vite 8
winget install -e --id Mozilla.Firefox
winget install -e --id Ollama.Ollama
winget install -e --id Git.Git                    # optional but recommended
winget install -e --id Gyan.FFmpeg                # optional: browser microphone (WebM) decoding
winget install -e --id UB-Mannheim.TesseractOCR   # optional: OCR of images / scanned PDFs
```

**PostgreSQL 16** - the project's tests expect user `postgres`, password `logguardian_dev`, host `localhost`, port `5432`
(a development-only password on a database that listens on localhost only):

```powershell
winget install -e --id PostgreSQL.PostgreSQL.16 --override "--mode unattended --unattendedmodeui none --superpassword logguardian_dev --serverport 5432"
```

If the unattended override is rejected, install it with the normal wizard instead, choose password `logguardian_dev`, keep
port `5432`. Then **close every terminal and open a new one** so PATH updates take effect. Verify:

```powershell
python --version          # 3.12 or newer. If you see a Microsoft Store message, disable the "python.exe" App execution alias in Settings > Apps > Advanced app settings > App execution aliases.
node --version; npm --version
$env:PGPASSWORD = 'logguardian_dev'
& 'C:\Program Files\PostgreSQL\16\bin\psql.exe' -h localhost -U postgres -c "select version();"
Get-Service postgresql*   # Status must be Running
firefox --version         # if "not recognized", that is fine: the E2E also looks in C:\Program Files\Mozilla Firefox
ollama --version
```

Optional but helpful: enable long paths once (administrator), then reboot: `New-ItemProperty -Path HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force`

## Step 3 - Install the application (5-10 min)

```powershell
Set-Location C:\LogGuardianAI
.\check-environment.ps1                                  # read every line; fix required items first
.\setup.ps1 -Dev -WithVoice -WithSiteBuilder             # venv, pip, npm ci, .env with generated secrets, migrations, first admin
```

`-WithVoice` downloads about 200 MB (Whisper + Piper, SHA-256 pinned). `-WithSiteBuilder` installs the pinned Vite toolchain
for the Website Builder. Both are optional; leave them out and those two features are reported "not installed" rather than faked.

The generated admin login is `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` in `backend\.env`.

## Step 4 - Set up the real AI model (5-15 min)

```powershell
ollama pull llama3.2          # about 2 GB. Any model your RAM can hold works; pass its name later.
ollama run llama3.2 "Say hello in five words."     # type /bye to leave. You should see a real sentence.
(Invoke-WebRequest http://127.0.0.1:11434/api/tags -UseBasicParsing).Content   # the model is listed
```

The first request after a pull is slow (the model loads into memory); later ones are fast. No API key and no account.
Check where it runs: `ollama ps` shows `100% GPU`, `100% CPU` or a split.

## Step 5 - One command that verifies everything

```powershell
Set-Location C:\LogGuardianAI
.\verify-windows.ps1 -OllamaModel llama3.2 -WithWsl      # drop -WithWsl until you have done Step 7
```

It stops on nothing: every phase is recorded as **PASSED / FAILED / BLOCKED / SKIPPED**, and a phase is PASSED only when its
command exited 0. It runs, in order:

1. machine facts (OS build, RAM, GPU, tool versions) -> `reports\windows\machine.json`
2. prerequisites (`check-environment.ps1`) and an import check of every backend dependency
3. the contrast guard (`npm run check:contrast` logic) over the whole frontend, a **real PowerShell parse of every `.ps1`**
   (PowerShell's own parser, on your machine), and a pattern-based secret scan (`scripts\scan_secrets.py`)
4. **the project suite** (`verify-project.ps1`): test database, fresh-install migrations and a downgrade/upgrade round trip,
   the **full backend pytest suite**, live Ollama pytest, `pip-audit`, frontend **lint, vitest, production build, npm audit**,
   and a start / health / admin login / protected-route / anonymous-401 smoke test
5. a lifecycle check: `run.ps1` / `stop.ps1` twice; ports 8000 and 5173 must be released and the recorded processes gone
6. `scripts\verify_ollama.py`: real server, model installed, non-empty answer, streaming chunks, unknown model rejected, CPU/GPU
7. **the real Firefox end-to-end run** (`e2e\run_e2e.py`) on a fresh database and the built frontend: login (wrong password
   rejected, anonymous redirected), all 29 protected pages load without the error boundary, axe accessibility (including
   contrast) on every page plus populated states, these workflows through the browser - data analysis upload with computed
   statistics and an AI explanation, a real Vite website build with validation, an assistant chat streamed from **your real
   model**, the Piper read-aloud button, marketplace and agent-tools pages - then a **live API sweep** (below), and finally proof
   that both servers were stopped and their ports released
8. the WSL2 plugin sandbox leg (only with `-WithWsl`)

Output: `reports\windows\WINDOWS_VERIFICATION_REPORT.md` (read this), `windows-verification.json`, `logs\*.log`, and an
`evidence-<timestamp>.zip`. The final verdict is one of:

* `VERIFIED on this machine` - everything ran and passed (this needs `-WithWsl` and a model, otherwise phases are skipped/blocked)
* `PARTIALLY VERIFIED` - everything that ran passed, but some phases did not run (they are listed)
* `NOT VERIFIED` - something failed or a required phase was blocked

### Coverage map - what actually checks each area

Be precise about this: the browser E2E drives a limited set of workflows. Everything else is covered at the API/logic level.

| Area | Browser E2E | Live API sweep | Backend pytest (PostgreSQL) | Other |
|---|---|---|---|---|
| Authentication, tokens, rate limits | login, wrong password, redirect | forged/anonymous token on **every** route | `test_api_integration`, `test_auth_rate_limiting`, `test_m8_security` | |
| Authorization (roles) | - | admin vs ordinary-user sweep, admin-only count | `test_phase7_hardening`, `test_existing_endpoints_regression` | |
| Organization isolation | - | - | `test_phase7_idor_logs`, `test_phase7_idor_repos`, `test_infrastructure_endpoints`, `test_plugin_marketplace_api` | |
| Plugin signatures, trust, revocation | - | - | `test_plugin_signing_package`, `test_plugin_manifest_v2`, `test_plugin_archive_integrity`, `test_plugin_revocation_trust_cli` | WSL2 leg |
| Agent Tool Gateway, approvals, real sandbox | `/agent-tools`, `/marketplace` render | route auth | `test_agent_tool_gateway`, `test_e2e_gateway_sandbox` (sandbox part **skips on native Windows**) | **WSL2 leg runs them for real** |
| Ollama and local AI | assistant chat, data explanation (real model) | - | `tests/live/*` (streaming, abort, missing model, data interpretation, website draft) | `verify_ollama.py` |
| Voice | Piper button only | - | `test_local_voice` (needs `-WithVoice`) | |
| Data analysis, website builder | full workflow | route auth | `test_data_analysis`, `test_data_interpretation`, `test_website_builder`, `test_website_vite` | |
| Research, documents, memory | page loads + axe | route auth, no 5xx | `test_m3_research_core`, `test_file_intel_*`, `test_attachments_api`, `test_context_graph*`, `test_semantic_search` | |
| Coding, agents, workflows | page loads + axe | route auth, no 5xx | `test_m4_coding_primitives`, `test_multi_agent*`, `test_workflow_*`, `test_ai_orchestrator` | |
| Monitoring, incidents, infrastructure, repositories | page loads + axe | route auth, no 5xx | `test_system_health`, `test_incident_prediction*`, `test_infrastructure_*`, `test_repositor*` | |
| Migrations, install, start/stop | fresh `alembic upgrade head` | - | `test_migration*`, `test_env_examples` | `verify-project.ps1`, lifecycle phase |
| Security, dependencies, secrets | - | public-route allowlist | `test_m8_security`, `test_encryption` | `pip-audit`, `npm audit`, secret scan below |
| Windows scripts | - | - | `test_windows_compat` (emulation only) | **this procedure is the only real test** |

A "page loads + axe" cell means only that: the page renders without crashing and has no serious accessibility violations. It does
**not** mean the workflow behind it was exercised in a browser. If you need those browser workflows, they must be added to
`e2e\run_e2e.py`; that is not done today.

### The live API sweep

`e2e\api_sweep.py` reads the running server's own `/openapi.json` and, over real HTTP: lists every public route and fails on any
not on an explicit allowlist; calls **every protected route anonymously and with a forged token** (must be 401/403, never 2xx or
5xx); calls every parameterless GET as the admin and as a freshly registered ordinary user (no 5xx; reports how many are
admin-only). Run it alone against a running app: `python e2e\api_sweep.py --api http://127.0.0.1:8000 --username <admin> --password <pw>`.
If it flags an "unexpected public route", confirm it is intentional and add it to `PUBLIC_ALLOWLIST`; do not just silence it.

## Step 6 - If you prefer to run each part yourself

All commands from `C:\LogGuardianAI`. These are what `verify-windows.ps1` runs, individually.

```powershell
# --- run the application -------------------------------------------------------------------
.\run.ps1                      # backend http://127.0.0.1:8000  frontend http://localhost:5173 (dev server)
# open http://localhost:5173 and log in with the admin from backend\.env; API docs: http://127.0.0.1:8000/docs
.\stop.ps1                     # stops both and frees the ports

# --- backend: complete test suite (uses its own database "logguardian_test") ---------------
Set-Location backend
.\.venv\Scripts\python.exe -m pytest -q -rs -p no:cacheprovider        # -rs lists every skip and why
.\.venv\Scripts\python.exe -m pytest -q tests\test_windows_compat.py tests\test_verify_ollama_script.py
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt --no-deps --disable-pip
Set-Location ..

# --- database: fresh-install migration round trip ------------------------------------------
Set-Location backend
$env:DATABASE_URL = 'postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/logguardian_manual'
.\.venv\Scripts\python.exe ..\scripts\ensure_database.py $env:DATABASE_URL
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current          # must end with (head)
.\.venv\Scripts\python.exe -m alembic downgrade -1
.\.venv\Scripts\python.exe -m alembic upgrade head
Remove-Item Env:\DATABASE_URL
Set-Location ..

# --- secret scan and PowerShell syntax -----------------------------------------------------
.\backend\.venv\Scripts\python.exe scripts\scan_secrets.py
Get-ChildItem -Recurse -Filter *.ps1 -File | Where-Object FullName -notmatch 'node_modules|\\\.venv' | ForEach-Object {
    $t = $null; $e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$t, [ref]$e)
    if ($e) { "$($_.Name): $($e | ForEach-Object Message)" } else { "ok  $($_.Name)" } }

# --- frontend ------------------------------------------------------------------------------
Set-Location frontend
npm run check:contrast
npm run lint
npm test
npm run build
npm audit
Set-Location ..

# --- live Ollama integration tests (streaming, abort, missing model, data analysis, website draft) ---
$env:LG_LIVE_OLLAMA_URL = 'http://127.0.0.1:11434'; $env:LG_LIVE_OLLAMA_MODEL = 'llama3.2'
Set-Location backend; .\.venv\Scripts\python.exe -m pytest tests\live -q -rs -p no:cacheprovider; Set-Location ..
.\backend\.venv\Scripts\python.exe scripts\verify_ollama.py --model llama3.2 --report reports\windows\ollama-report.json

# --- real Firefox end-to-end (requires "npm run build" above, and ports 8000/5173 free) -------
.\backend\.venv\Scripts\python.exe -m pip install -r e2e\requirements-e2e.txt
.\backend\.venv\Scripts\python.exe e2e\run_e2e.py --ollama-model llama3.2 --report reports\windows\e2e-report.json
#   optional: --firefox "C:\Program Files\Mozilla Firefox\firefox.exe"   --geckodriver C:\tools\geckodriver.exe
```

### Firefox and Playwright - read this

The end-to-end suite is **Selenium + geckodriver driving your installed Firefox** (headless). Selenium 4 downloads a
matching geckodriver automatically the first time (one-time internet access). Behind a corporate proxy, download
`geckodriver.exe` from the Mozilla releases page and pass `--geckodriver`.

I did **not** add a Playwright runner. Playwright's Firefox is a separately patched build that geckodriver cannot drive, so it
would be a second, untested E2E suite rather than a way of running this one. If you also want Playwright coverage, that is a
deliberate separate piece of work; say so and it can be added on top.

## Step 7 - The real plugin sandbox in WSL2 (15-25 min)

Administrator PowerShell, once (reboot if asked):

```powershell
wsl --install -d Ubuntu-24.04
wsl -l -v                       # the VERSION column must say 2
```

Open the Ubuntu window once to create your Linux user, then in it:

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip postgresql
sudo service postgresql start
sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'logguardian_dev';"
```

Back in Windows PowerShell:

```powershell
Set-Location C:\LogGuardianAI
wsl bash scripts/verify_wsl_sandbox.sh
# or, as part of the full run:   .\verify-windows.ps1 -OllamaModel llama3.2 -WithWsl
```

The script copies the project into the Linux filesystem, installs dependencies in a venv, then:

1. runs the project's own **isolation probe** (filesystem canary unreadable, no network sockets, no fork/exec, capabilities
   dropped, environment scrubbed, ...); it must report `verified: true`
2. runs the sandbox and plugin signing/integrity/trust tests with `LG_REQUIRE_SANDBOX_TESTS=1`, so a sandbox that cannot be
   established **fails** instead of skipping, and it fails the phase if any test was skipped
3. runs the Agent Tool Gateway -> approval -> real sandbox execution tests through the real API against PostgreSQL

Exit code 0 = passed, 1 = failed, **3 = blocked** (a prerequisite is missing; it prints the exact command to fix it). If the
probe says the kernel cannot provide the sandbox, retry with `wsl sudo bash scripts/verify_wsl_sandbox.sh` (root mode).

## Step 8 - Read the results

Open `reports\windows\WINDOWS_VERIFICATION_REPORT.md`. Then:

* **Skips on native Windows are expected** for the sandbox tests (and for tests that need Docker, Tesseract, FFmpeg or the
  voice engines if you did not install them). Check `pytest -rs` output: every skip must name one of those reasons. A skip with
  any other reason is a finding.
* Read `reports\windows\logs\ollama.log` and the assistant reply in `logs\e2e.log`. The script proves the model answers; whether
  the answers are good is your call.
* The one non-failure the earlier E2E reported (a light-theme warning) may appear again as WARNING. A WARNING is informational;
  a FAILED step is not.

### Sign-off checklist (tick each yourself; the report cannot do these)

- [ ] `verify-windows.ps1` verdict is `VERIFIED on this machine` (or every non-PASSED phase is explained and you accept it)
- [ ] The E2E report shows 0 FAILED and `meta.firefox` shows the Firefox version you installed
- [ ] `ollama-report.json` shows `processor` (CPU/GPU) and you read a sensible reply
- [ ] In a normal Firefox window: log in, open Assistant, send a message, watch it stream; open Dashboard, Plugins, Settings
- [ ] Dark and light theme both look right on those pages
- [ ] `.\stop.ps1` leaves nothing listening: `Get-NetTCPConnection -LocalPort 8000,5173 -ErrorAction SilentlyContinue` prints nothing
- [ ] The WSL2 sandbox leg printed `RESULT: PASSED`

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `running scripts is disabled` | execution policy | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force` and `Get-ChildItem -Recurse -File \| Unblock-File` |
| `check-environment` says port 8000/5173 in use | another program, or an old run | `.\stop.ps1`; else `Get-NetTCPConnection -LocalPort 8000 \| Select OwningProcess` then `Stop-Process -Id <pid>` |
| `password authentication failed for user "postgres"` | password is not `logguardian_dev` | `& 'C:\Program Files\PostgreSQL\16\bin\psql.exe' -U postgres -c "ALTER USER postgres PASSWORD 'logguardian_dev';"` |
| `npm ERR! EPERM` / `EBUSY` | OneDrive or antivirus locking `node_modules` | move the project to `C:\LogGuardianAI`; pause OneDrive; retry |
| `python` opens the Microsoft Store | Store alias shadows Python | turn off the python.exe/python3.exe App execution aliases; reopen the terminal |
| E2E: `Firefox found: FAILED` | non-standard install path | pass `--firefox "<path>\firefox.exe"` (or `-Firefox` to `verify-windows.ps1`) |
| E2E: geckodriver download fails | proxy or offline | download geckodriver.exe once, pass `--geckodriver` / `-GeckoDriver` |
| E2E: `port 8000 is free: FAILED` | app already running | `.\stop.ps1`, re-run |
| Ollama phase: timeout on the first call | model loading into memory | re-run once; use a smaller model on < 8 GB RAM |
| Ollama phase: `model not installed` | not pulled | `ollama pull <model>`; the name passed must match `ollama list` |
| `pip-audit` / `npm audit` BLOCKED | no internet or registry blocked | re-run with internet; these two phases are required for a full verdict |
| WSL script exit 3 | missing prerequisite | run the apt command it prints |

## What was and was not verified before you got this archive

Verified on Linux with real execution: 386 `unittest`-style backend tests (including the real Linux sandbox, the Windows-emulation
regression tests, and logic tests of the Ollama and API-sweep scripts against fake servers - which prove the scripts report
failures correctly, not that the app works); JSX/Python syntax; the migration graph shape; the static contrast guard. **Never executed by the author:**
every PowerShell script (only a heuristic linter ran), Windows itself, PostgreSQL, Firefox, Ollama, the 74 pytest-style test
modules, vitest, the build, and `e2e\run_e2e.py` in any environment. The first run on your machine is therefore the first real
test of those paths; expect that something may need fixing, and send back `evidence-*.zip`.

Do not rename or re-release the archive as final until this procedure's verdict is clean.
