#!/bin/bash
# Live end-to-end check of the plugin marketplace: starts the REAL backend (PostgreSQL, plugin runtime enabled, real sandbox),
# builds keys / trust store / signed packages with the documented `python -m app.plugins.cli` workflow, then drives the whole
# lifecycle through the frontend's own service layer (real axios + multipart): inspect, request, approve, install, enable,
# tool-call approval, sandboxed execution, update, rollback, then a signed revocation and uninstall.
#
# Prerequisites (see README / MARKETPLACE_GUIDE.md): Linux, Python venv with backend/requirements*.txt installed,
# `cd frontend && npm ci`, a reachable PostgreSQL server where this script may create/drop the database `logguardian_live`.
# Usage:  source <venv>/bin/activate;  PGPASSWORD=... [PGHOST=localhost PGUSER=postgres PGPORT=5432] ./scripts/live_marketplace_check.sh
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PGHOST="${PGHOST:-localhost}"; PGUSER="${PGUSER:-postgres}"; PGPORT="${PGPORT:-5432}"; : "${PGPASSWORD:?set PGPASSWORD}"; export PGPASSWORD
W="$(mktemp -d /tmp/lg-live.XXXXXX)"; PORT="${LIVE_PORT:-8000}"; API="http://localhost:$PORT/api"
export LOGGUARDIAN_KEY_PASSPHRASE='live-test-passphrase-12345'
DBURL="postgresql+psycopg2://$PGUSER:$PGPASSWORD@$PGHOST:$PGPORT/logguardian_live"
psql_() { psql -q -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" "$@"; }
cd "$ROOT/backend" || exit 1
C="python -m app.plugins.cli"
mkdir -p "$W/work" "$W/data"
$C keygen --out-dir "$W/keys" --name acme >/dev/null && $C keygen --out-dir "$W/keys" --name revauth >/dev/null || { echo "keygen failed"; exit 1; }
$C trust-add --trust "$W/trust.json" --public-key "$W/keys/acme.public.json" --publisher-id acme-corp --publisher-name "Acme Corp" >/dev/null
$C trust-add --trust "$W/trust.json" --public-key "$W/keys/revauth.public.json" --revocation-authority >/dev/null
$C revocation-create --key "$W/keys/revauth.private.pem" --sequence 1 --reason "initial empty list" -o "$W/revocations.json" >/dev/null
$C init "$W/meta" --id hello-meta --publisher-id acme-corp --publisher-name "Acme Corp" >/dev/null     # skeleton = metadata-only (execution.mode "disabled")
PYTHONPATH=. python - "$W" <<'PY'
import json, os, sys
from tests.test_runtime_service import make_manifest, ECHO_SRC
w = sys.argv[1]
for d, ver in (("exec-1.0", "1.0.0"), ("exec-1.1", "1.1.0")):
    os.makedirs(f"{w}/{d}/files", exist_ok=True)
    m = make_manifest(plugin_id="hello-exec", version=ver, approval=True, publisher=("acme-corp", "Acme Corp"))
    m.update(name="Hello Exec", description="Live-test plugin: upper-cases text inside the sandbox.", category="Developer Tools")
    json.dump(m, open(f"{w}/{d}/manifest.json", "w"), indent=1)
    open(f"{w}/{d}/files/main.py", "w").write(ECHO_SRC)
PY
for pair in meta:meta-0.1.0 exec-1.0:exec-1.0.0 exec-1.1:exec-1.1.0; do
  src=${pair%%:*}; out=${pair##*:}
  $C validate "$W/$src" >/dev/null && $C build "$W/$src" -o "$W/$out.lgpkg" >/dev/null && $C sign "$W/$out.lgpkg" --key "$W/keys/acme.private.pem" -o "$W/$out.signed.lgpkg" >/dev/null || { echo "package build failed: $src"; exit 1; }
done
psql_ -c "DROP DATABASE IF EXISTS logguardian_live WITH (FORCE)" -c "CREATE DATABASE logguardian_live" >/dev/null || { echo "cannot create database"; exit 1; }
export DATABASE_URL="$DBURL" ENVIRONMENT=development SEED_DEMO_DATA_ON_STARTUP=true \
  JWT_SECRET=live-test-jwt-secret-0123456789abcdef0123456789 AI_KEY_ENCRYPTION_SECRET=live-test-enc-secret-0123456789abcdef0123456789 \
  LG_PLUGIN_RUNTIME_ENABLED=true LG_PLUGIN_TRUST_STORE="$W/trust.json" LG_PLUGIN_REVOCATIONS="$W/revocations.json" LG_PLUGIN_DATA_DIR="$W/data" LG_PLUGIN_WORK_ROOT="$W/work"
python -m alembic upgrade head >"$W/alembic.log" 2>&1 || { echo "ALEMBIC FAILED"; tail -5 "$W/alembic.log"; exit 1; }
python -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" >"$W/server.log" 2>&1 &
SRV=$!; trap 'kill $SRV 2>/dev/null; wait $SRV 2>/dev/null' EXIT
for i in $(seq 1 60); do curl -s -m2 -o /dev/null "localhost:$PORT/docs" && break; sleep 1; done
curl -s -m2 -o /dev/null "localhost:$PORT/docs" || { echo "SERVER DID NOT START"; tail -20 "$W/server.log"; exit 1; }
reg() { curl -s -m15 -X POST "$API/auth/register" -H 'Content-Type: application/json' -d "{\"username\":\"$1\",\"email\":\"$1@example.com\",\"password\":\"LiveTest#Pass2026x\"}" >/dev/null; }
login() { curl -s -m15 -X POST "$API/auth/login" --data-urlencode "username=$1" --data-urlencode "password=LiveTest#Pass2026x" | python3 -c "import sys,json; print(json.load(sys.stdin).get('access_token',''))"; }
reg liveadmin; reg liveadmin2; reg livemember
psql_ -h "$PGHOST" -d logguardian_live -c "update users set role='admin' where username in ('liveadmin','liveadmin2')"
ADM=$(login liveadmin); ADM2=$(login liveadmin2); MEM=$(login livemember)
[ -n "$ADM" ] && [ -n "$ADM2" ] && [ -n "$MEM" ] || { echo "LOGIN FAILED"; tail -20 "$W/server.log"; exit 1; }
cd "$ROOT/frontend" || exit 1
export LIVE_API_URL="$API" VITE_API_URL="$API" LIVE_PKG_DIR="$W" LIVE_ADMIN_TOKEN="$ADM" LIVE_ADMIN2_TOKEN="$ADM2" LIVE_MEMBER_TOKEN="$MEM"
# files are named meta-0.1.0 / exec-* in $W; the live test reads them by those names
RC=0
echo "=== PHASE main (install lifecycle, approvals, sandbox execution, update, rollback)"
LIVE_PHASE=main npm run test:live 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | grep -E "✓|×|Tests |Test Files|Error" ; [ "${PIPESTATUS[0]}" -eq 0 ] || RC=1
KID=$(python3 -c "import json,sys;print(json.load(open('$W/keys/acme.public.json'))['key_id'])")
rm -f "$W/revocations.json"
(cd "$ROOT/backend" && $C revocation-create --key "$W/keys/revauth.private.pem" --sequence 2 --reason "live test: key compromised" --revoke-key "$KID" -o "$W/revocations.json" >/dev/null)
echo "=== PHASE revoked (signing key revoked by a signed revocation list)"
LIVE_PHASE=revoked npm run test:live 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | grep -E "✓|×|Tests |Test Files|Error" ; [ "${PIPESTATUS[0]}" -eq 0 ] || RC=1
ERR=$(grep -cE "Traceback| 500 " "$W/server.log"); echo "=== server tracebacks/5xx: $ERR"; [ "$ERR" -eq 0 ] || RC=1
[ $RC -eq 0 ] && echo "LIVE CHECK: PASS" || echo "LIVE CHECK: FAIL (logs in $W)"
exit $RC
