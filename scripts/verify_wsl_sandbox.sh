#!/usr/bin/env bash
# Real plugin-sandbox verification on Linux (intended for WSL2 Ubuntu 24.04 on a Windows 11 host).
#
# Why this exists: the plugin sandbox uses Linux namespaces + seccomp, so it cannot run on native Windows (by design it is
# reported "unavailable" there, never run unsandboxed). WSL2 runs a real Linux kernel, so the REAL sandbox can be verified there.
#
# Exit codes:  0 = every check ran and passed     1 = a check failed     3 = BLOCKED (a prerequisite is missing; nothing was falsely passed)
# Usage (from WSL):   bash scripts/verify_wsl_sandbox.sh
#   or from Windows:  .\verify-windows.ps1 -WithWsl      (or:  wsl bash scripts/verify_wsl_sandbox.sh)
set -u -o pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${LG_WSL_WORKDIR:-$HOME/lg-verify}"
VENV="${LG_WSL_VENV:-$HOME/lg-verify-venv}"
FAILED=0
BLOCKED=0

say()  { printf '%s\n' "$*"; }
pass() { say "[PASSED ] $*"; }
fail() { say "[FAILED ] $*"; FAILED=$((FAILED + 1)); }
block() { say "[BLOCKED] $*"; BLOCKED=$((BLOCKED + 1)); }
finish() {
  say ""
  if [ "$FAILED" -gt 0 ]; then say "RESULT: FAILED ($FAILED failed, $BLOCKED blocked)"; exit 1; fi
  if [ "$BLOCKED" -gt 0 ]; then say "RESULT: BLOCKED ($BLOCKED prerequisite(s) missing; no sandbox claim is made)"; exit 3; fi
  say "RESULT: PASSED (all sandbox checks ran and passed on this Linux kernel)"; exit 0
}

say "== environment =="
say "kernel : $(uname -srm)"
say "distro : $(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME")"
if grep -qi microsoft /proc/version 2>/dev/null; then say "WSL    : yes ($(grep -oi 'wsl[0-9]*' /proc/version | head -1))"; else say "WSL    : no (plain Linux - also acceptable)"; fi
say "user   : $(id -un) (uid $(id -u))"

# ---- prerequisites (never installed silently; exact commands are printed) ----------------------
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
  block "Python 3.12+ not found. Run:  sudo apt update && sudo apt install -y python3 python3-venv python3-pip"; finish
fi
if ! python3 -c 'import venv, ensurepip' >/dev/null 2>&1; then
  block "python3-venv missing. Run:  sudo apt install -y python3-venv python3-pip"; finish
fi
PY_REAL="$(python3 -c 'import sys,os; print(os.path.realpath(sys.executable))')"
case "$PY_REAL" in
  /usr/*) pass "interpreter is a system Python under /usr ($PY_REAL)";;
  *) block "python3 resolves to $PY_REAL - the sandbox only trusts a system interpreter under /usr (do not use pyenv/conda here)"; finish;;
esac

# ---- copy the project onto the Linux filesystem ---------------------------------------------------
# /mnt/c does not support Linux permissions the way the permission tests expect, and is much slower.
say ""; say "== copying project to $WORK (excluding node_modules, .venv, dist, data, logs, reports) =="
rm -rf "$WORK" && mkdir -p "$WORK"
( cd "$SRC" && tar --exclude=node_modules --exclude=.venv --exclude=dist --exclude=.git --exclude=logs --exclude=reports \
      --exclude=backend/data --exclude=__pycache__ --exclude=.run -cf - . ) | ( cd "$WORK" && tar -xf - )
[ -f "$WORK/backend/requirements.txt" ] && pass "project copied" || { fail "copy failed"; finish; }
find "$WORK" -name '*.sh' -o -name '*.py' | xargs sed -i 's/\r$//' 2>/dev/null   # in case Windows converted line endings

# ---- python environment -----------------------------------------------------------------------------
say ""; say "== python environment =="
if [ ! -x "$VENV/bin/python" ]; then python3 -m venv "$VENV" || { block "could not create venv"; finish; }; fi
if "$VENV/bin/python" -m pip install --quiet -r "$WORK/backend/requirements.txt" -r "$WORK/backend/requirements-dev.txt" >/tmp/lg-wsl-pip.log 2>&1; then
  pass "dependencies installed from requirements.txt + requirements-dev.txt"
else
  tail -5 /tmp/lg-wsl-pip.log; block "pip install failed (needs internet; see /tmp/lg-wsl-pip.log)"; finish
fi
PYV="$VENV/bin/python"

# ---- 1. the project's own isolation probe -----------------------------------------------------------
say ""; say "== isolation probe (the project's own self-test of the sandbox boundary) =="
PROBE_OUT="$(cd "$WORK/backend" && "$PYV" - <<'PY'
import json, sys
sys.path.insert(0, ".")
from app.plugins.runtime import probe
from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
b = LinuxNamespaceBackend()
ok, why = b.static_check()
if not ok:
    print(json.dumps({"static_ok": False, "why": why})); sys.exit(2)
rep = probe.run_probe(b)
d = rep.__dict__
print(json.dumps({"static_ok": True, "verified": d.get("isolation_verified"), "mode": d.get("mode"), "failed": d.get("failed"),
                  "reason": d.get("reason"), "checks": d.get("checks")}))
sys.exit(0 if d.get("isolation_verified") else 1)
PY
)"; PROBE_CODE=$?
say "$PROBE_OUT"
if [ $PROBE_CODE -eq 0 ]; then pass "isolation probe: verified"
elif [ $PROBE_CODE -eq 2 ]; then
  block "kernel cannot provide the sandbox here. Try 'sudo bash scripts/verify_wsl_sandbox.sh' (root mode) and make sure WSL is WSL2 ('wsl -l -v' shows VERSION 2)."
  finish
else fail "isolation probe did NOT verify the boundary (see JSON above)"; fi

# ---- 2. sandbox + plugin supply-chain tests, with silent skips turned into failures ----------------
say ""; say "== sandbox and plugin tests (no database needed) =="
export LG_REQUIRE_SANDBOX_TESTS=1
cd "$WORK/backend"
"$PYV" -m pytest -q --no-header -p no:cacheprovider -W ignore -rs \
    tests/test_runtime_sandbox.py tests/test_runtime_core.py tests/test_runtime_service.py tests/test_runtime_router_glue.py \
    tests/test_plugin_archive_integrity.py tests/test_plugin_manifest_v2.py tests/test_plugin_revocation_trust_cli.py \
    tests/test_plugin_signing_package.py tests/test_windows_compat.py >/tmp/lg-wsl-sandbox.log 2>&1
CODE=$?
SUMMARY="$(grep -E '[0-9]+ (passed|failed|error)' /tmp/lg-wsl-sandbox.log | tail -1)"
say "pytest: $SUMMARY"
SKIPPED="$(grep -Eo '[0-9]+ skipped' /tmp/lg-wsl-sandbox.log | tail -1)"
if [ $CODE -eq 0 ] && [ -z "$SKIPPED" ]; then pass "sandbox/plugin tests: $SUMMARY"
elif [ $CODE -eq 0 ]; then fail "tests passed but some were SKIPPED ($SKIPPED) - a skipped sandbox test proves nothing"; grep -i skip /tmp/lg-wsl-sandbox.log | head -10
else fail "sandbox/plugin tests failed"; tail -30 /tmp/lg-wsl-sandbox.log; fi

# ---- 3. full gateway -> approval -> real sandbox execution (needs PostgreSQL) ------------------------
say ""; say "== Agent Tool Gateway -> approval -> sandbox, through the real API (needs PostgreSQL) =="
if command -v pg_isready >/dev/null 2>&1 && pg_isready -h localhost -p 5432 >/dev/null 2>&1; then
  "$PYV" -m pytest -q --no-header -p no:cacheprovider -W ignore -rs tests/test_e2e_gateway_sandbox.py tests/test_plugin_marketplace_api.py \
      >/tmp/lg-wsl-gateway.log 2>&1
  CODE=$?; SUMMARY="$(grep -E '[0-9]+ (passed|failed|error)' /tmp/lg-wsl-gateway.log | tail -1)"; SKIPPED="$(grep -Eo '[0-9]+ skipped' /tmp/lg-wsl-gateway.log | tail -1)"
  if [ $CODE -eq 0 ] && [ -z "$SKIPPED" ]; then pass "gateway end-to-end: $SUMMARY"
  elif [ $CODE -eq 0 ]; then fail "gateway tests passed with SKIPS ($SKIPPED)"
  else fail "gateway end-to-end failed: $SUMMARY"; tail -30 /tmp/lg-wsl-gateway.log; fi
else
  block "PostgreSQL is not reachable on localhost:5432 inside WSL. Run:  sudo apt install -y postgresql && sudo service postgresql start && sudo -u postgres psql -c \"ALTER USER postgres PASSWORD 'logguardian_dev';\"  then run this script again."
fi

finish
