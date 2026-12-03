# Plugin SDK Guide

Starter SDK helper: `backend/app/plugins/sdk.py` exposes `load_manifest(path)` which parses JSON and validates it. Supported Python is the version used by the backend environment. This is a manifest helper, not a tool-execution SDK; no agent tool registration or event runtime is exposed yet. Run `pytest backend/tests/test_m11_plugin_manifest.py` from the configured backend environment.

---

## Plugin builder CLI (added)

`python -m app.plugins.cli` (run from `backend/`) provides `init`, `validate`, `keygen`, `build`, `sign`, `inspect`,
`verify`, `trust-add`, `trust-retire`, `revocation-create` and `revocation-verify`. See
**PLUGIN_SIGNING_AND_REVOCATION.md** for workflows. The CLI performs no execution of plugin code. Test utilities and
event/tool SDK helpers are still not implemented.
