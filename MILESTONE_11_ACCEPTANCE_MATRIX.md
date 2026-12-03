> **Historical document (Milestone 11).** Rows marked SUPERSEDED were completed or re-verified in Step 3; the current status is in `STEP3_ACCEPTANCE_MATRIX.md`.

# Milestone 11 Acceptance Matrix — Repaired Checkpoint

| Requirement | Status | Evidence | Verification / remaining work |
|---|---|---|---|
| Preserve existing project files | PASS | Existing project carried forward; targeted additive changes | Full regression suite still BLOCKED |
| ZIP readability and safe member paths | PASS | Archive opened; no absolute or `..` paths | Fresh ZIP re-check at release |
| Python syntax compilation | PASS | compileall exit code 0 | Re-run after future edits |
| Strict manifest validation (v1, legacy) | PASS | 16 dependency-light checks + 10 legacy pytest-style tests run via shim | Unchanged behaviour except the SemVer `+` fix below |
| Manifest v2 schema, strict, backward compatible | PASS | `tests.test_plugin_manifest_v2`: 54 tests incl. 3000-case fuzz; v1 and all 5 catalogue entries still validate | `python scripts/verify_plugin_security_foundation.py` |
| SemVer `+build` metadata regression fix | PASS | 3 regression tests; previously `1.0.0+build.5` was rejected and `1.0.0\\build` accepted | — |
| Catalogue metadata | PASS | Five curated local entries validate | Not live integrations |
| Organization membership required | PASS (static) | Endpoint guards reject missing organization IDs | Live authorization and cross-tenant tests BLOCKED |
| Admin check for install/lifecycle | PASS (static) | Server-side role gate | Live auth tests BLOCKED |
| Plugin metadata install/disable/uninstall | BLOCKED | ORM and API implementation present | PostgreSQL-backed endpoint tests not run |
| Organization foreign keys | BLOCKED | ORM and migration declare FKs | Live upgrade/downgrade against PostgreSQL required |
| Alembic plugin model registration | PASS (static) | `env.py` imports `models_plugin` | `alembic check`/upgrade still BLOCKED |
| Third-party isolated execution (metadata catalogue `/api/v1/plugins`) | PASS (unchanged) | Activation on the catalogue still returns HTTP 409; it never runs code | Executable plugins use the separate runtime below |
| Isolated execution runtime: Linux namespaces + seccomp (root mode and unprivileged user-namespace mode) | PASS (this host only) | 54-check gate passes in both modes; 57 live adversarial tests x 2 modes; 18/18 security-control mutations caught | Shared-kernel sandbox; x86_64 Linux only; not a VM |
| Fail-closed gate: execution BLOCKED unless isolation verified on the current host | PASS | Gate + 9 negative controls + strict-mode test; service returns 503 and plugin never runs | Re-probes hourly or on admin request |
| Ed25519 package signing and verification (library + CLI) | PASS | `tests.test_plugin_signing_package`, `tests.test_plugin_revocation_trust_cli`; 17/17 security-control mutations caught | Trust store is a local file; not wired to HTTP routes |
| Package integrity and archive safety | PASS | `tests.test_plugin_archive_integrity` 40 tests (traversal, symlink, duplicates, collisions, bombs, lying headers, 3000 fuzz mutations); exhaustive single-bit-flip test | ZIP container metadata is not authenticated, but verified content is |
| Revocation list (key/publisher/package/digest), anti-rollback, expiry | PASS | Signed envelope, 90-day max validity, persisted sequence high-water mark | Offline file only; no online distribution or transparency log |
| Key rotation (active/retired/expiry windows) | PASS | Rotation workflow tests (library and CLI) | Key custody/HSM not implemented |
| Package lifecycle service: install / enable / disable / update / rollback / uninstall with full Step 1 verification | PASS | 47 service tests incl. org isolation, revocation after install, tampered blob, hash-chained audit | SQLite single-node store (not PostgreSQL) |
| Lifecycle HTTP endpoints `/api/v1/plugin-runtime/*` | PASS (router logic) / BLOCKED (HTTP level) | 12 router tests with stubbed FastAPI + AST auth checks; HTTP/OpenAPI tests need FastAPI | Off by default; 503 until configured |
| Approval flow (human admin, single-use, input-bound, expiring) | PASS | Agents/members cannot approve; concurrent reuse runs once; update invalidates approvals | — |
| Network: default deny + hostname allow-list via egress broker | PASS (local TLS) / BLOCKED (real internet) | 32 core tests incl. real TLS round trip + SSRF/rebinding cases; end-to-end through the sandbox | No outbound reachability test possible without network |
| Resource limits: CPU, memory (RLIMIT_AS), wall time, storage quota, fds, logs, output | PASS | Memory bomb, CPU spin, sleep, disk/inode fill, fd exhaustion, log flood, output flood, thread bomb | cgroup-based limits NOT IMPLEMENTED |
| cgroups v2 resource control | FAIL (on this host: no controllers delegated) | `cat /sys/fs/cgroup/unified/cgroup.controllers` -> `hugetlb` only | Not used |
| cgroups v1 resource control | NOT IMPLEMENTED | v1 memory/pids are writable here but not integrated | Would add RSS/pids accounting |
| AppArmor / SELinux confinement | NOT IMPLEMENTED (unavailable on this host) | No LSM present | — |
| Docker / Podman backend | NOT IMPLEMENTED | No container runtime to build or test against | Windows route = WSL2 |
| Windows 11 native execution | BLOCKED | Linux namespaces required | WSL2 untested |
| Frontend lifecycle/approval UI | SUPERSEDED (implemented in Step 3) | See `STEP3_ACCEPTANCE_MATRIX.md` | — |
| Agent tool registration for plugins | NOT IMPLEMENTED | Service already enforces agents cannot administer or self-approve | Later step |
| Secret configuration storage | NOT IMPLEMENTED | Secret config values refused | — |
| Dependency inspection / resolution | NOT IMPLEMENTED | Manifest declares dependency ranges only | Resolver not built |
| Publisher verification beyond local trust store | NOT IMPLEMENTED | No registry or identity proofing | Trust is administrator-configured |
| Real external plugin integrations | NOT IMPLEMENTED | Catalogue descriptions disclose non-live status | Implement and test each connector |
| Plugin SDK | PASS (limited) | Manifest loader/validator helper | No execution/tool/event SDK or test utilities |
| Package builder / validation / signing CLI | PASS | `python -m app.plugins.cli` (init, validate, keygen, build, sign, inspect, verify, trust-*, revocation-*) | CLI exercised end to end in tests |
| Developer workspace | NOT IMPLEMENTED | No constrained developer workspace | Implement only with isolated runtime |
| Agent capability integration | NOT IMPLEMENTED | No plugin tool registration | Add server-side capability/approval integration |
| Executable workflow templates | NOT IMPLEMENTED | Existing workflow engine is separate | Implement and test actual templates |
| Basic catalogue UI | SUPERSEDED (React marketplace in Step 3) | The legacy HTML page at `/api/v1/plugins/ui` still exists; the supported UI is `/marketplace` | — |
| Full frontend marketplace UX | SUPERSEDED (implemented in Step 3) | See `STEP3_ACCEPTANCE_MATRIX.md` | — |
| Full backend pytest suite | BLOCKED | Collection fails: missing `psycopg2`; zero tests ran | Install declared dependencies and run full suite |
| Frontend build and tests | SUPERSEDED | Run and passing in Step 3; see `STEP3_TEST_REPORT.md` | — |
| Live API and tenant isolation | BLOCKED | No live PostgreSQL/backend test session | Run authenticated multi-tenant tests |
| Dependency/security scans | BLOCKED | Not run | Run pip-audit/npm audit/secret/container scans |
| Fresh installation, Docker, backup/restore, load tests | BLOCKED | Not executed | Verify in clean environment |
| Free-first local operation | PASS (design) | Local Ollama and deterministic fallback documented | Local model quality/hardware vary; hosting may cost |
| Guaranteed ₹0 for every use case | NOT IMPLEMENTED | External services/hosting can incur charges | No such guarantee is made |
| Proven superiority to all AI tools | NOT IMPLEMENTED | No independent comparative benchmark | Define benchmarks and evaluate against named baselines |

## Verification evidence (Step 2: isolated runtime)

- `python scripts/verify_plugin_runtime.py` -> overall PASS: Step 1 188/188; runtime 148 tests (root mode, 0 skipped) and 148 tests (unprivileged user-namespace mode, 1 root-only skip), 0 failed.
- `python scripts/collect_isolation_evidence.py` -> `PLUGIN_RUNTIME_ISOLATION_EVIDENCE.txt` (raw probe outputs, exit codes, trivial-plugin boundary test).
- `python scripts/mutation_check_runtime.py` -> 18/18 mutations caught (first run had 3 survivors; two were a test-harness skip-masking flaw, one a redundant layer; fixed and documented in `AUDIT_AND_REPAIR_REPORT.md`).

## Verification evidence (plugin security foundation)

- `python scripts/verify_plugin_security_foundation.py` -> compileall PASS; 188 tests, 0 failed (54 + 40 + 51 + 43).
- Legacy `verify_m11_manifest_unit.py` -> 16 passed, 0 failed.
- Verification never enables execution: `execution_enabled` is always `false`; activation still returns HTTP 409.
- BLOCKED in this environment (no network/services): full backend pytest suite, PostgreSQL migrations, frontend build/tests, pip-audit/npm audit, Docker, Ollama.

## Release decision
**Development checkpoint only. Not production-certified. Plugin execution must remain disabled.**
