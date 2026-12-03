# Plugin Security Foundation — Release Report

**Scope:** manifest v2, Ed25519 package signing/verification, package integrity + archive safety, plugin-builder CLI,
signed revocation list. **Not in scope / not done:** plugin runtime sandbox, HTTP upload/install endpoints, marketplace UI,
integrations, agent integration. Plugin execution remains disabled (HTTP 409) and is **not** claimed secure.

## New files (all under `backend/` unless noted)
| File | Purpose |
|---|---|
| `app/plugins/manifest_v2.py` | Strict v2 schema, strict JSON parsing, v1/v2 dispatch |
| `app/plugins/archive.py` | Hardened in-memory ZIP reader and deterministic writer |
| `app/plugins/integrity.py` | `INTEGRITY.json` build/verify (SHA-256, sizes, canonical form) |
| `app/plugins/signing.py` | Ed25519 keys, encrypted PEM, 0600 exclusive key files, domain-separated signatures |
| `app/plugins/trust.py` | Trust store: publishers, keys, rotation (active/retired), validity windows, atomic save |
| `app/plugins/revocation.py` | Signed revocation lists, 90-day validity, sequence high-water mark |
| `app/plugins/package.py` | build / sign / inspect / verify pipeline, secret scan |
| `app/plugins/cli.py`, `__main__.py` | `python -m app.plugins.cli ...` |
| `app/plugins/canonical.py`, `errors.py` | Canonical JSON, strict parsing, exception hierarchy |
| `tests/test_plugin_*.py`, `tests/plugin_sec_helpers.py` | 188 tests |
| `scripts/verify_plugin_security_foundation.py` | One-command verification |
| `../PLUGIN_SIGNING_AND_REVOCATION.md` | Key generation, signing, verification, rotation, revocation |

Modified: `app/plugins/__init__.py` (SemVer regex fix only), `requirements.txt` (+`cryptography`), `PLUGIN_SECURITY.md`,
`PLUGIN_MANIFEST_SPEC.md`, `PLUGIN_SDK_GUIDE.md`, `AUDIT_AND_REPAIR_REPORT.md`, `MILESTONE_11_ACCEPTANCE_MATRIX.md`.
No router, model, migration or frontend file was changed.

## Results (environment: Python 3.12, `cryptography` 50.0.2, no network, no PostgreSQL/Docker/pytest)
| Check | Status | Command | Result |
|---|---|---|---|
| Python compilation | PASS | `python -m compileall -q app tests scripts` | exit 0 |
| Manifest v2 tests | PASS | `python -m unittest tests.test_plugin_manifest_v2` | 54 / 0 failed |
| Archive + integrity tests | PASS | `... tests.test_plugin_archive_integrity` | 40 / 0 failed |
| Signing + package tests | PASS | `... tests.test_plugin_signing_package` | 51 / 0 failed |
| Revocation + trust + CLI tests | PASS | `... tests.test_plugin_revocation_trust_cli` | 43 / 0 failed |
| Legacy manifest script | PASS | `python scripts/verify_m11_manifest_unit.py` | 16 passed |
| Legacy pytest-style manifest tests | PASS | run via function shim (pytest unavailable) | 10 passed |
| Security-control mutation check | PASS | manual script, not shipped | 17/17 caught (2 needed both redundant layers disabled) |
| Existing backend pytest suite | BLOCKED | — | pytest/fastapi/psycopg2 not installed |
| PostgreSQL migration checks | BLOCKED | — | no PostgreSQL |
| Frontend install/test/build/lint | BLOCKED | — | no network / node_modules |
| pip-audit / npm audit | BLOCKED | — | no network |
| Plugin runtime sandbox | NOT IMPLEMENTED | — | separate task |

Run `cd backend && python scripts/verify_plugin_security_foundation.py` to reproduce the first six rows.
