#!/usr/bin/env python3
"""One-command verification for Step 1 (security foundation) + Step 2 (isolated runtime).

Run from backend/:  python scripts/verify_plugin_runtime.py            (writes JSON to stdout, exit 0 only if all PASS)

* Step 1 suites must still total 188 tests.
* Live sandbox suites run with LG_REQUIRE_SANDBOX_TESTS=1 whenever the host passes the static capability check, so a
  regression in the isolation layer FAILS instead of being silently skipped.
* If the host cannot provide a sandbox (non-Linux, no namespaces) live tests are reported BLOCKED, never PASS.
* When started as root and `setpriv` exists, the runtime suites are run a second time as an unprivileged uid to exercise the
  user-namespace mode (requires the source tree to be world-readable).
"""
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
STEP1 = ["tests.test_plugin_manifest_v2", "tests.test_plugin_archive_integrity",
         "tests.test_plugin_signing_package", "tests.test_plugin_revocation_trust_cli"]
RUNTIME = ["tests.test_runtime_core", "tests.test_runtime_sandbox", "tests.test_runtime_service", "tests.test_runtime_router_glue"]


def unittest_run(mods, env_extra=None, prefix=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **(env_extra or {}))
    cmd = (prefix or []) + [sys.executable, "-m", "unittest", *mods]
    if prefix:
        cmd = prefix + ["env", "PYTHONDONTWRITEBYTECODE=1"] + [f"{k}={v}" for k, v in (env_extra or {}).items()] + [sys.executable, "-m", "unittest", *mods]
    p = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=ROOT)
    tail = p.stderr.strip().splitlines()
    ran = re.search(r"Ran (\d+) tests", p.stderr)
    res = tail[-1] if tail else ""
    skipped = int(m.group(1)) if (m := re.search(r"skipped=(\d+)", res)) else 0
    failures = int(m.group(1)) if (m := re.search(r"failures=(\d+)", res)) else 0
    errors = int(m.group(1)) if (m := re.search(r"errors=(\d+)", res)) else 0
    return {"tests": int(ran.group(1)) if ran else 0, "failed": failures + errors, "skipped": skipped,
            "result": res, "returncode": p.returncode}


def main():
    report = {}
    from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
    static_ok, static_why = LinuxNamespaceBackend().static_check()
    report["host_static_check"] = {"ok": static_ok, "detail": static_why}
    c = subprocess.run([sys.executable, "-m", "compileall", "-q", "app", "tests", "scripts"], capture_output=True, text=True)
    report["compileall"] = "PASS" if c.returncode == 0 else "FAIL"

    s1 = unittest_run(STEP1)
    report["step1_suites"] = s1
    report["step1_status"] = "PASS" if s1["tests"] == 188 and s1["failed"] == 0 and s1["returncode"] == 0 else "FAIL"

    strict = {"LG_REQUIRE_SANDBOX_TESTS": "1"} if static_ok else {}
    rt = unittest_run(RUNTIME, strict)
    report["runtime_suites_primary_mode"] = dict(rt, mode="root" if os.geteuid() == 0 else "userns")
    live_blocked = (not static_ok) or rt["skipped"] > 1
    report["runtime_status"] = ("BLOCKED(live tests skipped)" if (live_blocked and rt["failed"] == 0) else
                                "PASS" if rt["failed"] == 0 and rt["returncode"] == 0 else "FAIL")

    if os.geteuid() == 0 and shutil.which("setpriv") and static_ok:
        un = unittest_run(RUNTIME, strict, prefix=["setpriv", "--reuid", "12345", "--regid", "12345", "--clear-groups"])
        report["runtime_suites_unprivileged_userns_mode"] = un
        report["runtime_unprivileged_status"] = "PASS" if un["failed"] == 0 and un["returncode"] == 0 and un["tests"] > 0 else "FAIL"
    else:
        report["runtime_unprivileged_status"] = "BLOCKED(needs root + setpriv to start an unprivileged run, or run this script as an unprivileged user)"

    # This script only exercises the Step-1 security suites and the runtime/sandbox suites. It deliberately does NOT claim
    # anything about the rest of the platform; those are verified by their own commands (listed here, never assumed).
    report["not_covered_by_this_script"] = {
        "HTTP-level marketplace API, tenant isolation, RBAC": "run: cd backend && python -m pytest tests/test_plugin_marketplace_api.py tests/test_marketplace_ui_contract.py",
        "full backend suite and PostgreSQL migrations": "run: cd backend && python -m pytest  (needs PostgreSQL; see README)",
        "frontend lint, tests, production build": "run: cd frontend && npm run lint && npx vitest run && npm run build",
        "Docker/Podman execution backend": "NOT IMPLEMENTED (Linux namespaces + seccomp is the only backend)",
        "Windows 11 native": "BLOCKED (Linux namespaces required; use WSL2)",
        "pip-audit / npm audit": "run: pip-audit -r backend/requirements.txt ; cd frontend && npm audit --omit=dev"}
    ok = (report["compileall"] == "PASS" and report["step1_status"] == "PASS" and report["runtime_status"] == "PASS"
          and report["runtime_unprivileged_status"] in ("PASS",) or (report["runtime_unprivileged_status"].startswith("BLOCKED")
          and report["compileall"] == "PASS" and report["step1_status"] == "PASS" and report["runtime_status"] == "PASS"))
    report["overall"] = "PASS" if ok else "FAIL"
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
