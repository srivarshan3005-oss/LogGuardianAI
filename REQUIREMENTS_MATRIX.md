# LogGuardianAI — Requirements-to-Implementation Matrix (release pass 3)

Status vocabulary: **PASSED** (executed here and passed) · **FAILED** · **BLOCKED** (cannot be run in the verification environment; reason given) ·
**NOT VERIFIED** (code exists; nothing here proves it works) · **NOT IMPLEMENTED**.
Environment: Ubuntu 24.04 (Linux 6.18, Firecracker VM, root), Python 3.12.3, Node 22.23, PostgreSQL 16.15 (real server), Ollama 0.40.19 (real binary), Firefox 161 (real browser), PowerShell 7.4.6 (Linux).
**Never run on Windows 11 / Windows PowerShell 5.1, never run with a real (non-toy) language model, never run with Docker.** Those are the three environment limits behind most BLOCKED / NOT VERIFIED rows.

## Release-gate numbers (work tree; the clean-extract re-run is in `FINAL_VERIFICATION_REPORT.md` delivered beside the archive)
| Check | Result |
|---|---|
| Backend `pytest -q`, all hard-fail flags on (`LG_REQUIRE_SANDBOX_TESTS`, `LG_REQUIRE_LOCAL_VOICE`, `LG_REQUIRE_SITE_TOOLCHAIN`, live Ollama) | **PASSED — 1468 passed, 0 failed, 0 skipped** |
| Frontend lint / `vitest` / production build | **PASSED** — 0 warnings, 0 errors / 501 passed, 3 skipped by design / built |
| Real-browser E2E (`e2e/run_e2e.py`, Firefox 161) | **PASSED — 51 passed, 0 failed, 1 informational WARNING** (light-theme contrast, see below) |
| `pip-audit` (base + voice requirements), `npm audit` (frontend incl. dev tooling; website toolchain) | **PASSED — no known vulnerabilities** (was 5 open dev advisories) |

## Requirements
| # | Requirement | Status | Evidence / gap |
|---|---|---|---|
| A | Chat: streaming (SSE), stop keeps partial, regenerate, edit, history, folders, model selection | **PASSED** incl. **real Ollama server** | 10 live tests (`tests/live`) + chat suites + real-browser chat. **Answer quality with a real model NOT VERIFIED** (only a random-weight protocol-test model was obtainable offline) |
| A | Honest "unavailable" state when no model is configured | **PASSED** | adapter tests + live unreachable-server test |
| B | Providers: Ollama (live), OpenAI-compatible, Anthropic, OpenAI, Gemini; keys encrypted; external off by default | Ollama **PASSED live (protocol)**. Others: mocked-HTTP tests PASSED; **live NOT VERIFIED** (need your own paid keys; optional by design) | `OLLAMA_ENABLED=false` default |
| C | Multi-agent: six analytical specialists, routing, traces | **PASSED** | `test_multi_agent*` |
| C | Agent Tool Gateway: human approval, no self-approval, single-use exact-input approvals, version/hash binding | **PASSED** | `test_agent_tool_gateway.py` (37) |
| C | **Real signed plugin → install → gateway → approval by a different admin → execution in the real sandbox** | **PASSED (new)** | `test_e2e_gateway_sandbox.py` (6, HTTP level, real Ed25519 package, real sandbox): plugin sees none of the host filesystem/env; changed input refused; replay refused; upgrade after approval blocks execution; untrusted publisher rejected; non-admin refused |
| D | Research: search abstraction, SSRF-guarded fetch, citations | Mocked-network tests PASSED; **live search BLOCKED** (no internet search provider reachable here) | `test_research*` |
| E | Coding projects: import, analysis, findings, patches, checkpoints, rollback | **PASSED** | `test_coding*` |
| E | Running a project's tests/code in isolation | **BLOCKED (needs Docker)**; code refuses host fallback | |
| F | Uploads, extraction, PDF/Office, OCR (pytesseract), image privacy, retrieval Q&A | Tests **PASSED**; Tesseract present here but **OCR quality on real documents NOT VERIFIED** | |
| F | Vision / image understanding | **NOT VERIFIED** (needs a vision-capable local model) | |
| G | Data analysis (CSV/TSV/XLSX, deterministic stats, findings, correlations, charts, safe CSV export) | **PASSED** | 20 tests with hand-computed expectations + page + real browser |
| G | **Optional AI interpretation, numbers stay deterministic** | **PASSED (new)** — logic with scripted provider; shape against real Ollama | 12 tests + live test. Every figure in the prose is checked against computed values; raw rows never sent; governance applied. **Real-model explanation quality NOT VERIFIED** |
| H | Website builder: static generator, escaped output, validation, reproducible ZIP | **PASSED** | 13 tests |
| H | **AI draft** (spec only, strict validation, repair, no code from the model) | **PASSED (new)** — logic with scripted provider; real-model path correctly *rejected* a random-weight draft | **Real-model draft quality NOT VERIFIED** |
| H | **Real framework build (Vite 8 + React 19), validated** | **PASSED (new)** | 19 tests: real builds, bundle executed in jsdom == prerender, 10 hostile strings inert, cleanup, concurrency cap, network namespace verified, validator rejects each defect class; real-browser UI flow. Network isolation is Linux-only |
| I | Memory: explicit memories, preferences, edit/delete, scoping | **PASSED** | `test_conversation_intelligence*` |
| J | **Local voice: Whisper STT + Piper TTS, offline** | **PASSED (new, real engines)** | 14 tests: Piper speech → API → Whisper transcription round trip, WebM/Opus via FFmpeg, silence, hostile/oversized/spoofed audio, shell-metacharacter text, cross-user access. **NOT VERIFIED:** a real microphone and audio playback in a browser; non-English; Windows |
| J | Browser Web Speech fallback | Unchanged; **NOT VERIFIED** (needs interactive browser) | |
| K | Background jobs: task view, workflows, cancel, scheduler, audit | **PASSED** | `test_tasks*`, `test_workflow*` |
| L | Monitoring: ingestion, search, anomalies, incidents, timeline, infrastructure, repository intelligence, alerting, reports, audit | **PASSED** (tests + all pages load in real Firefox) | **Live Docker/Kubernetes collectors BLOCKED** |
| M | Plugin ecosystem: manifest, signing, trust, revocation, marketplace, lifecycle, rollback, SDK | **PASSED** | 7 plugin + 5 runtime test files |
| M | **Runtime sandbox isolation** | **PASSED on this host (changed from BLOCKED)** | The runtime uses Linux namespaces + seccomp (not Docker). Self-test passes; 148 runtime tests + the E2E above ran with 0 skips. **Linux only; NOT VERIFIED on Windows/macOS/other kernels.** Plugin execution is blocked (never unsandboxed) when isolation cannot be verified |
| N | AuthN/Z, RBAC, org isolation, rate limits, audit, redaction, SSRF, upload security | **PASSED** | suites + real-browser login/redirect |
| N | Dependency audits | **PASSED** — pip-audit 0, npm audit 0 (prod+dev, toolchain) | dev advisories resolved by regenerating the lockfile with npm 11 (`npm audit fix` crashes in npm 10.9.9, an npm bug); `npm ci` with npm 10 verified; oxlint pinned to 1.71 line to keep 0 lint warnings |
| N | Secret scan of the archive | See `FINAL_VERIFICATION_REPORT.md` | |
| N | Local-first: no third-party requests from the UI | **PASSED (fixed)** — removed a Google Fonts `@import` | |
| — | **Accessibility** | **PASSED for the checkable part; see `docs/ACCESSIBILITY.md`** | axe-core in jsdom over every page (error/empty states) + real Firefox incl. colour contrast over 32 pages and 4 populated states: 0 violations, after fixing 9 defect classes. **Light theme FAILS colour contrast. Keyboard, focus, zoom, mobile, screen readers NOT VERIFIED** |
| — | Fresh PostgreSQL migration + round trip | **PASSED** | `verify-project.ps1`; E2E starts from an empty database |
| — | Five PowerShell scripts (+ `-WithVoice`, `-WithSiteBuilder`, audits, live-Ollama step) | **PASSED under PowerShell 7 on Linux**; parse and AST scan clean for PS7-only syntax (no ternary, `&&`/`\|\|`, `$IsWindows`, 3-arg `Join-Path`, PS7-only parameters) | **NOT VERIFIED on Windows 11 / Windows PowerShell 5.1** (a static scan cannot prove runtime behaviour) |
| — | Windows 11 end-to-end install | **BLOCKED** (no Windows host) | run `.\check-environment.ps1`, `.\setup.ps1 -Dev`, `.\verify-project.ps1` and send `reports\verification-report.md` |
| — | Hardware-dependent local-LLM latency/memory | **NOT VERIFIED** | |
| — | Chat-LLM function calling | Deferred by decision D1 (unchanged) | |

## Defects found by this pass (none caught by the pre-existing tests)
1. **Browser recordings were rejected:** `MediaRecorder` WebM has no duration header and `inspect_audio_duration` refused it. Fixed (measures decoded length); regression test.
2. **Stylesheet imported Google Fonts** — a third-party call in a local-first app. Removed.
3. **Accessibility:** unlabelled controls, skipped/missing headings, missing/nested `<main>`, an account button whose name omitted its visible text, and widespread low contrast (3.1-3.9:1 body text, 1.9-2.5:1 for slate-600, 3.6-3.8:1 on white-on-cyan/emerald buttons). Fixed centrally where possible.
4. Stale user-facing text said microphone audio always goes to a cloud provider, and the environment check said the plugin sandbox needs Docker. Both corrected.
5. `requirements-voice` was unpinned (unauditable); pinned.
6. Redaction scope clarified, not changed: the platform redactor removes **credentials**, not personal data such as emails. Data-interpretation therefore sends aggregates only and discloses that column names are sent.

## Environment limits (cannot be removed from here)
No Windows host · no Docker · no registry from which to pull a real LLM (only a random-weight protocol-test model) · no internet search provider · no microphone or audio device.
