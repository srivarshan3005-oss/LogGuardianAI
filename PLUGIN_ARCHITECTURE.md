# Plugin Architecture

Milestone 11 introduces a **declarative metadata catalogue and organization-scoped plugin registry**. Plugin metadata is validated in `backend/app/plugins`; lifecycle records and audit events use SQLAlchemy tables. API routes are `/api/v1/plugins`. The current release intentionally does not load, import, or execute third-party code. Catalogue entries marked `catalog-only` are descriptive discovery records, not live integrations. Registration is disabled-state metadata only.

## Components
- Manifest validator: `backend/app/plugins/__init__.py`
- Metadata storage: `backend/app/models_plugin.py`
- Router: `backend/app/routers/plugins.py`
- Migration: `backend/alembic/versions/m11_plugin_ecosystem.py`
- Legacy catalogue page (the supported UI is now the React marketplace at `/marketplace`, see `MARKETPLACE_GUIDE.md`): authenticated token is entered in-page and held only in memory; `/api/v1/plugins/ui`
- SDK helper: `backend/app/plugins/sdk.py`

A secure sandbox/runtime, signed remote catalogue, package installation and executing tools are **not included**; activation is blocked by design.

---

**Update (Step 2):** executable signed packages are run by the separate plugin runtime documented in `PLUGIN_RUNTIME_ARCHITECTURE.md`.
The metadata catalogue described above is unchanged and still never executes code.
