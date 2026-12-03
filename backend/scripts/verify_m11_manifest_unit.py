#!/usr/bin/env python3
"""Dependency-light unit verification for the declarative plugin manifest contract."""
from __future__ import annotations
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.plugins import CATALOG, validate_manifest  # noqa: E402

BASE = {
    "id": "sample-log-reader",
    "name": "Sample Reader",
    "version": "1.0.0",
    "publisher": "Local",
    "execution": "declarative",
    "capabilities": ["read_logs"],
    "permissions": ["read logs"],
    "api_compatibility": "v1",
}

def main() -> int:
    cases = [
        ("valid manifest", BASE, False),
        ("non-object", [], True),
        ("path traversal id", {**BASE, "id": "../unsafe"}, True),
        ("arbitrary execution", {**BASE, "execution": "python"}, True),
        ("unknown capability", {**BASE, "capabilities": ["host_shell"]}, True),
        ("unhashable capability", {**BASE, "capabilities": [{"x": 1}]}, True),
        ("bad semantic version", {**BASE, "version": "latest"}, True),
        ("unknown field", {**BASE, "shell_command": "whoami"}, True),
        ("oversized description", {**BASE, "description": "x" * 501}, True),
        ("duplicate permissions", {**BASE, "permissions": ["read", "read"]}, True),
        ("wrong API version", {**BASE, "api_compatibility": "v99"}, True),
    ]
    results = []
    for name, manifest, should_fail in cases:
        try:
            errors = validate_manifest(manifest)
            passed = bool(errors) if should_fail else not errors
            results.append({"case": name, "status": "PASS" if passed else "FAIL", "errors": errors})
        except Exception as exc:
            results.append({"case": name, "status": "FAIL", "errors": [f"raised {type(exc).__name__}: {exc}"]})
    for item in CATALOG:
        errors = validate_manifest(item)
        results.append({"case": "catalogue:" + item["id"], "status": "PASS" if not errors else "FAIL", "errors": errors})
    print(json.dumps({"checks": results, "passed": sum(x["status"] == "PASS" for x in results),
                      "failed": sum(x["status"] == "FAIL" for x in results)}, indent=2))
    return 1 if any(x["status"] == "FAIL" for x in results) else 0

if __name__ == "__main__":
    raise SystemExit(main())
