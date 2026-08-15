#!/usr/bin/env bash
# LogGuardian AI — one-command dev startup (backend + frontend, no Docker required).
#
# Requires: Python 3.11+, Node 18+, and a reachable PostgreSQL server
# (see scripts/wait_for_postgres.py for a one-liner to start one via Docker
# if you don't already have one running).
set -e

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "== LogGuardian AI — setup =="
python3 "$ROOT_DIR/scripts/generate_env.py"

echo ""
echo "== LogGuardian AI — checking PostgreSQL =="
python3 "$ROOT_DIR/scripts/wait_for_postgres.py" 10

echo ""
echo "== LogGuardian AI — starting backend =="
cd "$ROOT_DIR/backend"
python3 -m venv venv 2>/dev/null || true
# shellcheck disable=SC1091
source venv/bin/activate
pip install --quiet -r requirements.txt
uvicorn app.main:app --reload --port 8000 &
BACKEND_PID=$!

cleanup() {
  echo ""
  echo "Stopping backend (pid $BACKEND_PID)..."
  kill "$BACKEND_PID" 2>/dev/null || true
}
trap cleanup EXIT

echo "== LogGuardian AI — starting frontend =="
cd "$ROOT_DIR/frontend"
npm install
npm run dev
