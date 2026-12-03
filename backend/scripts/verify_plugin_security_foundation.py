#!/usr/bin/env python3
"""Run every plugin-security-foundation check that needs no external services.

Usage (from backend/):  python scripts/verify_plugin_security_foundation.py
Exit code 0 only if everything passed. Uses only the standard library + `cryptography`.
"""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

SUITES = ["tests.test_plugin_manifest_v2", "tests.test_plugin_archive_integrity",
          "tests.test_plugin_signing_package", "tests.test_plugin_revocation_trust_cli"]


def main() -> int:
    report = {}
    c = subprocess.run([sys.executable, "-m", "compileall", "-q", "app", "tests", "scripts"], capture_output=True, text=True)
    report["compileall"] = "PASS" if c.returncode == 0 else "FAIL"
    total = failed = 0
    per = {}
    for name in SUITES:
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        res = unittest.TextTestRunner(stream=open(os.devnull, "w"), verbosity=0).run(suite)
        bad = len(res.failures) + len(res.errors)
        per[name] = {"tests": res.testsRun, "failed": bad}
        total += res.testsRun; failed += bad
    report["suites"] = per
    report["total_tests"], report["total_failed"] = total, failed
    legacy = subprocess.run([sys.executable, "scripts/verify_m11_manifest_unit.py"], capture_output=True, text=True)
    report["legacy_manifest_unit_script"] = "PASS" if legacy.returncode == 0 else "FAIL"
    report["status"] = "PASS" if failed == 0 and total > 0 and report["compileall"] == "PASS" \
        and report["legacy_manifest_unit_script"] == "PASS" else "FAIL"
    report["not_run"] = {"pytest suite": "BLOCKED (pytest/fastapi/psycopg2 not installed)",
                         "postgres migrations": "BLOCKED", "frontend": "BLOCKED", "pip-audit": "BLOCKED"}
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
