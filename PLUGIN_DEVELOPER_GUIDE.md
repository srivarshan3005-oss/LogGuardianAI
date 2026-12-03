# Developer Guide

1. Copy `backend/app/plugins/manifest.example.json` into your plugin project.
2. Edit the metadata fields only; supported capability allow-list is in `app/plugins/__init__.py`.
3. Validate locally: `cd backend && python -c "from app.plugins.sdk import load_manifest; print(load_manifest('../app/plugins/manifest.example.json') )"` (adjust the path for your file).
4. Add tests using `validate_manifest`. There is no package upload or runtime loader in this release.
5. Review permission declarations with an organization administrator. Catalogue installation stores disabled metadata only.
