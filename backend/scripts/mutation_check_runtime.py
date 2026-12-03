#!/usr/bin/env python3
"""Manual mutation check for the plugin runtime: disable one security control at a time and confirm the test
suite fails. Not part of the normal verify run (slow). Usage (from backend/): python scripts/mutation_check_runtime.py"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
P = "app/plugins/runtime/"
SVC = ["tests.test_runtime_service"]
CORE = ["tests.test_runtime_core", "tests.test_runtime_service"]
LIVE = ["tests.test_runtime_sandbox"]

MUTATIONS = [
    (P + "service.py", 'res = verify_package(package, self.trust, rl, platform_version=self.platform_version)',
     'res = verify_package(package, self.trust, None, platform_version=self.platform_version, skip_revocation_check=True)',
     "revocation list ignored at execution time", SVC),
    (P + "service.py", "            report = self.gate.require()\n", "            report = type('R', (), {'isolation_verified': True})()\n",
     "isolation gate skipped at execution", SVC),
    (P + "service.py", "if not bound or not self.store.consume_approval(", "if not self.store.consume_approval(",
     "approval not bound to exact call", SVC),
    (P + "store.py", "\"UPDATE approvals SET status='consumed' WHERE org_id=? AND id=? AND status='approved' \"", "\"UPDATE approvals SET status='consumed' WHERE org_id=? AND id=? \"",
     "approval consumable without being approved", SVC),
    (P + "service.py", 'if actor.kind != "user" or actor.role != "admin":\n            self._audit(actor, "approval_decision_refused"', 'if actor.role != "admin":\n            self._audit(actor, "approval_decision_refused"',
     "agents may approve their own calls", SVC),
    (P + "service.py", 'if actor.role != "admin" or actor.kind not in ("user", "system"):', 'if actor.role != "admin":',
     "agents may administer plugins", SVC),
    (P + "store.py", '"SELECT * FROM installs WHERE org_id=? AND plugin_id=?", (org, plugin_id)', '"SELECT * FROM installs WHERE plugin_id=?", (plugin_id,)',
     "organisation filter removed from installs", SVC),
    (P + "service.py", "validate_against_schema(tool[\"output_schema\"], raw.output, \"output\")", "pass",
     "plugin output not validated", SVC),
    (P + "service.py", "validate_against_schema(tool[\"input_schema\"], tool_input, \"input\")", "pass",
     "tool input not validated", SVC),
    (P + "service.py", 'if exc.code == "revoked":\n                self.store.set_status', 'if False:\n                self.store.set_status',
     "revoked plugin not auto-disabled", SVC),
    (P + "policy.py", "if not needed <= granted_permissions:", "if False:", "ungranted permissions allowed", CORE),
    (P + "policy.py", "chosen = declared_hosts if granted_hosts is None else (declared_hosts & set(granted_hosts))", "chosen = declared_hosts",
     "declared-but-not-granted hostnames reachable", CORE + LIVE),
    (P + "egress.py", "        if not self._allow_private:\n            bad", "        if False:\n            bad", "private/rebinding addresses allowed", CORE),
    (P + "egress.py", "        if host not in self.allowed:", "        if False:", "hostname allow-list bypassed", CORE),
    (P + "backend_linux.py", "            os.killpg(proc.pid, signal.SIGKILL)\n        except (ProcessLookupError, PermissionError):\n            pass\n        try:\n            proc.kill()", "            pass\n        except (ProcessLookupError, PermissionError):\n            pass\n        try:\n            pass", "sandbox processes never killed on timeout", LIVE),
    (P + "backend_linux.py", "            shutil.rmtree(base, ignore_errors=True)\n            res.cleanup_ok", "            res.cleanup_ok", "scratch directory not cleaned up", LIVE),
    (P + "backend_linux.py", "                    room = LOG_CAP_BYTES - len(logs)", "                    room = 10 ** 9", "plugin log size unbounded", LIVE),
    (P + "launcher.py", '    resource.setrlimit(resource.RLIMIT_CPU, (cfg["cpu_seconds"], cfg["cpu_seconds"] + 1))\n', "", "CPU rlimit removed", LIVE),
]


def run(mods):
    r = subprocess.run([sys.executable, "-m", "unittest", *mods], capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", LG_REQUIRE_SANDBOX_TESTS="1"))
    return r.returncode != 0


def main():
    survivors = 0
    for path, old, new, label, mods in MUTATIONS:
        with open(path) as fh:
            src = fh.read()
        if old not in src:
            print("PATTERN-MISSING", label); survivors += 1; continue
        with open(path, "w") as fh:
            fh.write(src.replace(old, new, 1))
        try:
            caught = run(mods)
        finally:
            with open(path, "w") as fh:
                fh.write(src)
        print(("CAUGHT   " if caught else "SURVIVED ") + label)
        survivors += 0 if caught else 1
    print("survivors:", survivors)
    return 0 if survivors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
