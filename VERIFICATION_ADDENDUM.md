# Verification addendum (independent re-inspection)

This addendum records what an independent re-inspection actually executed, what it changed, and what it could **not** verify.
It does not replace earlier reports; it corrects the record where they cannot be reproduced.

## Environment of this re-inspection

No network (DNS fails), no `pip`/`npm` installs possible. Present: Python 3.12, Node 22, `cryptography`, `PyJWT` 2.7, `psutil`,
`Pillow`, `openpyxl`, `python-docx`, `pypdf` 6.17, esbuild, Chromium. **Absent:** fastapi, sqlalchemy, pydantic, alembic, pytest,
httpx, slowapi, vite, vitest, recharts, react-router, oxlint, jsdom, **Firefox**, geckodriver, PostgreSQL, Ollama, PowerShell, Windows.

## The reported E2E failure (`bg-cyan-600`)

* The shipped `reports/e2e-report.json` contains 52 results: 51 PASSED and 1 informational WARNING (light theme). It records **no
  FAILED step** and no `bg-cyan-600`. The "46 of 47" run described in the brief is not what this archive contains.
* There is **no non-hover `bg-cyan-600`** in `frontend/src`. The only uses were `hover:bg-cyan-600` (3 buttons) and
  translucent `bg-cyan-600/20` tab pills (these pass).
* Root cause (a hypothesis consistent with the evidence, **not reproduced in a browser**): white text on `cyan-600` is
  3.68:1 (< 4.5:1). axe-core only evaluates the *current* pseudo-state, so after a Selenium click the pointer rests on the
  button, `:hover` applies, and the contrast rule fires. That makes the failure depend on which element was last clicked.
* Fix: hover backgrounds darkened so every state is >= 4.5:1. A static guard (`npm run check:contrast`) now fails the
  build for any `text-white` control whose resting **or hover** background is below 4.5:1.

| File | Change | White-text contrast |
|---|---|---|
| `components/marketplace/shared.jsx` (`btnPrimary`) | `hover:bg-cyan-600` -> `hover:bg-cyan-800` | 3.68 -> 7.27 |
| `components/marketplace/shared.jsx` (`btnDanger`) | `hover:bg-red-500` -> `hover:bg-red-700` | 3.76 -> 6.47 |
| `components/assistant/MessageBubble.jsx` | `hover:bg-cyan-600` -> `hover:bg-cyan-800` | 3.68 -> 7.27 |
| `components/assistant/ProviderStatusDialog.jsx` | `hover:bg-cyan-600` -> `hover:bg-cyan-800` | 3.68 -> 7.27 |
| `components/assistant/ConfirmDialog.jsx` | `hover:bg-red-500` -> `hover:bg-red-700` | 3.76 -> 6.47 |
| `pages/EditProfilePage.jsx` (avatar button) | `bg-cyan-500 hover:bg-cyan-400` -> `bg-cyan-700 hover:bg-cyan-800` | 2.43 / 1.81 -> 5.36 / 7.27 |
| `components/Header.jsx` (unread badge, 9px text) | `bg-red-500` -> `bg-red-700` | 3.76 -> 6.47 |
| `pages/TeamPage.jsx` (avatar initials) | gradient `from-cyan-400 to-indigo-600` -> `from-cyan-700 to-indigo-700` | 1.81 -> 5.36 at the light end |

The Header badge and Team initials were **not** caught by the E2E at all: the badge only renders with unread notifications
(none on a fresh database) and axe cannot evaluate gradient backgrounds.

Proof the guard detects the defect: against the original tree it reports 8 violations (exit 1); against the patched tree it
reports none (exit 0).

## Other changes

* `*.ps1` and `start.bat` normalized to CRLF; `.gitattributes` added. The originals were LF-only. `start.bat` relies on
  `goto :error` / `:error` / `goto :eof` labels, which cmd.exe can fail to resolve in LF-only files. **Not testable here.**
  (An interim note in this work claiming "mixed" endings was wrong and is withdrawn; originals were uniformly LF.)

## What was actually executed here

| Check | Result |
|---|---|
| `node frontend/scripts/check-contrast-classes.mjs` | OK, 145 files (original tree: 8 violations) |
| esbuild JSX parse of all 194 frontend `.js/.jsx` files | 0 failures (syntax only; not a build) |
| `python -m compileall` of 322 Python files | 0 errors (syntax only) |
| Alembic revision graph (static) | 23 revisions, 1 root, 1 head (`s4agentbind02`), no dangling/duplicate ids. `alembic upgrade` **not run** |
| Backend `unittest`-style tests that load without the web stack | **366 run, 0 failures, 0 errors, 0 skipped** |
| of which: plugin archive/manifest/trust/revocation/signing | 188 |
| of which: runtime sandbox (real Linux namespaces/seccomp) | 57; `probe.run_probe` -> `isolation_verified: True`, `failed: []` (ran as **root mode**) |
| of which: runtime core / service / router glue, research core | 32 + 47 + 12 + 30 |
| Secret scan (regex) | no real secrets; all hits are intentional test fixtures. Production config fails closed on placeholder/short/default secrets (source-read) |

## NOT executed / NOT verified (environment cannot)

* **Firefox E2E (all 47/52 steps): not rerun.** No Firefox, geckodriver, PostgreSQL, built frontend or backend deps.
  `reports/e2e-report.json` is the previous run's evidence, unmodified.
* **74 pytest-style backend test modules** (auth, authorization, org isolation, Agent Tool Gateway, approvals, Ollama,
  voice, data analysis, website builder, documents, memory, coding, agents, workflows, monitoring, incidents,
  infrastructure, repository intelligence, migrations-on-DB): not run (no pytest/sqlalchemy/fastapi/httpx).
* **Frontend unit tests (vitest), `vite build`, `oxlint`:** not run.
* **Dependency vulnerability scan (`pip-audit`, `npm audit`):** needs network; not run. Pinned versions were not independently
  checked against an index.
* **Ollama / local AI, Piper/Whisper voice:** not run. Note that the previous E2E used a *random-weight* model, so it proved
  plumbing and response shape, not answer quality.
* **Windows:** nothing executed. The `.ps1`/`.bat` files are ASCII-only (good for Windows PowerShell 5.1) and now CRLF, but
  syntax, behaviour, paths, services and `stop.ps1` process handling are unverified.
* **Rootless sandbox mode, non-Linux sandbox backends:** not exercised.

To close the gap on a machine with network + Firefox: `cd backend && pip install -r requirements.txt -r requirements-dev.txt
&& pytest`, `cd frontend && npm ci && npm run check:contrast && npm run lint && npm test && npm run build`, then
`python e2e/run_e2e.py --firefox ... --geckodriver ... --ollama-model <real model>`.

---

# Round 2: preparation for verification on a real Windows 11 machine

Nothing below was executed on Windows. Everything in this round was written and tested on Linux only. The entry point is
**`docs/WINDOWS_VERIFICATION.md`** and the one-command runner **`.\verify-windows.ps1`**.

## Source defects found by reading the code, and fixed

| # | Defect (Windows) | Fix | Evidence |
|---|---|---|---|
| 1 | `LinuxNamespaceBackend()` called `os.getuid()`, which does not exist on Windows. `select_backend()` built it *before* its availability check, so enabling the plugin runtime on Windows raised `AttributeError` instead of failing closed with "isolation unavailable" | `select_backend` returns `UnavailableBackend` on non-Linux before constructing; the constructor no longer needs `getuid` | `tests/test_windows_compat.py`; the same tests **fail against the original code** with the predicted `AttributeError` |
| 2 | Local TTS: default Piper path has no extension, installer writes `piper.exe`, `_piper()` never tried `.exe`, so TTS reported "not installed" after a successful Windows install | `winproc.resolve_executable` | unit tests (emulated Windows) |
| 3 | Piper was started with `PATH=/usr/bin:/bin` and no `SYSTEMROOT`; ffmpeg, LibreOffice and the Vite build lacked `SYSTEMROOT`/`TEMP`/`TMP` | `winproc.minimal_env` (strict no-op on POSIX; copies only non-secret Windows essentials, never `JWT_SECRET` etc.) | unit tests incl. a no-secret-leak assertion |
| 4 | `e2e/run_e2e.py`: `os.killpg` does not exist on Windows and cleanup swallowed the error, so servers were **never stopped** and kept ports 8000/5173; `Popen(["npx", ...])` cannot resolve `npx.cmd`; log files held open blocked temp-dir deletion; Piper path lacked `.exe`; `--firefox/--geckodriver` mandatory | `taskkill /T /F` process-tree kill, `node vite.js` direct launch, handle closing, `.exe`, Firefox auto-detect, optional geckodriver (Selenium Manager) | compiles; **never run** |
| 5 | Backend logs could hit cp1252 encoding errors on non-ASCII text when redirected | `PYTHONUTF8=1` in `run.ps1` and the runner | not run |

## New verification tooling (all untested on Windows)

* `verify-windows.ps1`: orchestrates machine facts, prerequisites, real PowerShell parse of all `.ps1`, secret scan, contrast guard,
  `verify-project.ps1`, a start/stop/restart leak check, real Ollama, real Firefox E2E, optional WSL2 sandbox. PASSED only on exit 0;
  verdict `VERIFIED` requires nothing skipped or blocked.
* `e2e/api_sweep.py` (also run inside the E2E): reads the live `/openapi.json` and checks every route anonymous / forged-token / admin /
  ordinary user. Added because the browser E2E drives only a handful of workflows; the previous guide text overstated it.
* `scripts/verify_ollama.py`: real server, model installed, non-empty answer, streaming, unknown model rejected, CPU/GPU.
* `scripts/verify_wsl_sandbox.sh`: real sandbox in WSL2; skips are turned into failures; exit 3 = blocked.
* `scripts/scan_secrets.py`, `scripts/lint_ps_compat.py` (heuristic PowerShell 5.1 lint; not a parser).
* The E2E runner now also records the Firefox version, OS, assistant reply length, and proves ports were released.

## Bugs in my own new tooling, found by negative controls (kept as regression tests)

* Fake Ollama server rejected `name` while serving `name:latest` (fake was wrong, fixed).
* API sweep skipped empty operation objects (`if not op`), so routes could be silently omitted. Fixed to `is None`.
* Secret scanner's regex began with `\b`, so `DB_PASSWORD = "..."` was invisible. Fixed; also stopped flagging identifiers, URL
  paths and the documented dev password.
* Orchestrator read `.step` on E2E results whose key is `name`.

## Executed on Linux this round

386 + 5 `unittest`-style backend tests (0 failures): original 366, Windows-compat 8, Ollama-script 7, API-sweep 5, scanner 5 (the
last 17 are logic tests against fakes and temp dirs; they prove the scripts report failures correctly, not that the app works).
`bash -n` on the WSL script; its prerequisite and copy steps ran and it exited 3 (BLOCKED, no network), never "passed".
The embedded isolation probe returned `verified: true` here. Linter: 8 PowerShell files, 0 findings.

## Still NOT verified by anyone

Windows itself; every PowerShell script's behaviour; PostgreSQL; Firefox and `e2e/run_e2e.py` (in any environment, including the new
code paths); Ollama and any real model; the 74 pytest-style test modules; vitest, lint, build; `pip-audit`/`npm audit`; WSL2.
The archive is therefore still **not** a verified release and keeps its `-patched` name.
