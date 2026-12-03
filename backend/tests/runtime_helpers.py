"""Helpers for live sandbox tests. Live tests are SKIPPED (reported as BLOCKED) when this host
cannot provide a verified isolation boundary - they never fall back to running code on the host."""
import atexit
import functools
import os
import shutil
import tempfile
import unittest

from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
from app.plugins.runtime.policy import SandboxPolicy
from app.plugins.runtime.probe import RuntimeGate

_BACKEND = None
_GATE = None


def backend():
    global _BACKEND, _GATE
    if _BACKEND is None:
        # private scratch root per test process: assertions about leftovers can never be polluted by other runs
        root = tempfile.mkdtemp(prefix="lgtest-work-")
        atexit.register(shutil.rmtree, root, True)
        _BACKEND = LinuxNamespaceBackend(work_root=root)
        _GATE = RuntimeGate(_BACKEND)
    return _BACKEND


def gate():
    backend()
    return _GATE


def sandbox_verified():
    rep = gate().report()
    return rep.available and rep.isolation_verified, rep


def _must_not_skip() -> bool:
    return os.environ.get("LG_REQUIRE_SANDBOX_TESTS") == "1"


def requires_sandbox(obj):
    """Decorator for live tests (class or function).

    Default: skip (reported as BLOCKED) when this host has no verified isolation boundary.
    With LG_REQUIRE_SANDBOX_TESTS=1 (set by the verify scripts on hosts whose static check passes) an unverified
    boundary is a hard FAILURE, so a regression in the isolation layer can never hide behind skipped tests."""
    ok, rep = sandbox_verified()
    if ok:
        return obj
    msg = "no verified isolation boundary on this host (%s)" % (rep.reason or "unavailable")
    if not _must_not_skip():
        return unittest.skip("BLOCKED: " + msg)(obj)
    if isinstance(obj, type):
        return type(obj.__name__, (unittest.TestCase,), {"test_isolation_boundary_must_be_verified":
                    lambda self: self.fail("LG_REQUIRE_SANDBOX_TESTS=1 but " + msg)})

    @functools.wraps(obj)
    def failing(self, *a, **k):
        self.fail("LG_REQUIRE_SANDBOX_TESTS=1 but " + msg)
    return failing


def run_plugin(source, inp=None, *, files=None, egress=None, tool="t", **pol):
    pol.setdefault("cpu_seconds", 5)
    pol.setdefault("memory_mb", 64)
    pol.setdefault("timeout_seconds", 10)
    pol.setdefault("output_kb", 64)
    policy = SandboxPolicy(plugin_id="adv-plugin", version="1.0.0", tool=tool, entrypoint="main.py", **pol)
    payload = {"files/main.py": source.encode() if isinstance(source, str) else source}
    payload.update(files or {})
    return backend().run(policy, payload, {"input": inp or {}, "ctx": {}}, egress=egress)


def leftover_dirs():
    root = backend().work_root
    return sorted(os.listdir(root)) if os.path.isdir(root) else []
