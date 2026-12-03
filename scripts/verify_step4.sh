#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
python -m compileall -q app tests
python -m app.plugins.cli lint-v2 examples/agent-tool-plugin/manifest.json
python -m app.plugins.cli agent-test examples/agent-tool-plugin/manifest.json summarize_incident examples/agent-tool-plugin/sample-input.json
pytest -q
alembic upgrade head
cd "$ROOT/frontend"
npm ci
npm test
npm run lint
npm run build
