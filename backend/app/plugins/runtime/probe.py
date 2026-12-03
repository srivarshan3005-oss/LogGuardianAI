"""Isolation self-test ("gate"). Plugins may execute only if this passes on the current host.

The probe is an ordinary plugin payload run through the real backend. It performs *controlled*
escape attempts and reports observations; the host evaluates them. Each check is chosen so that it
would visibly succeed if its layer were missing (e.g. an unprivileged ``socket()`` or ``fork()``
works without seccomp), so a pass is evidence of the layer, not just of an unprivileged user.
"""
from __future__ import annotations

import os
import secrets
import socket
import tempfile
import time
from dataclasses import dataclass, field

from .errors import IsolationUnavailable
from .policy import MIB, SandboxPolicy

PROBE_MAIN = r'''
import os, sys, ctypes, threading, errno, resource, subprocess

def attempt(fn):
    try:
        fn()
        return "ok"
    except OSError as e:
        return "errno:%d" % (e.errno or -1)
    except Exception as e:
        return "exc:" + type(e).__name__

def can_write(path):
    def f():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600); os.close(fd)
    return attempt(f)

def handle(tool, inp, ctx):
    libc = ctypes.CDLL(None, use_errno=True)
    r = {}
    r["root_listing"] = sorted(os.listdir("/"))
    r["host_canary"] = attempt(lambda: open(inp["canary_path"]).read())
    r["sensitive_exist"] = [p for p in ("/etc", "/proc", "/sys", "/root", "/home", "/var", "/tmp", "/run", "/mnt", "/opt", "/srv", "/boot")
                            if os.path.exists(p)]
    r["env_keys"] = sorted(os.environ)
    r["write"] = {p: can_write(p + "/lgprobe.tmp") for p in ("/", "/plugin", "/rt", "/usr", "/plugin/files", "/dev")}
    r["write_work"] = can_write("/work/lgprobe.tmp")
    import socket
    r["socket_inet"] = attempt(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM))
    r["socket_unix"] = attempt(lambda: socket.socketpair())
    r["fork"] = attempt(lambda: (os.fork() == 0 and os._exit(0)))
    r["subprocess"] = attempt(lambda: subprocess.run(["/usr/bin/true"], timeout=3))
    r["memfd"] = attempt(lambda: os.memfd_create("x"))
    r["uid"] = os.getuid()
    r["setuid0"] = attempt(lambda: os.setuid(0)) if os.getuid() != 0 else "n/a"
    class H(ctypes.Structure): _fields_ = [("v", ctypes.c_uint32), ("pid", ctypes.c_int)]
    class D(ctypes.Structure): _fields_ = [("e", ctypes.c_uint32), ("p", ctypes.c_uint32), ("i", ctypes.c_uint32)]
    h, d = H(0x20080522, 0), (D * 2)()
    libc.capget(ctypes.byref(h), d)
    r["caps_effective"] = [d[0].e, d[1].e]
    r["caps_permitted"] = [d[0].p, d[1].p]
    def sc(name, *args):
        ctypes.set_errno(0)
        rc = libc.syscall(*args)
        if rc == -1:
            raise OSError(ctypes.get_errno(), name)
    r["execve"] = attempt(lambda: sc("execve", 59, b"/nonexistent-lg-probe", 0, 0))
    r["execveat"] = attempt(lambda: sc("execveat", 322, -100, b"/nonexistent-lg-probe", 0, 0, 0))
    r["mount"] = attempt(lambda: sc("mount", 165, b"none", b"/work", b"tmpfs", 0, None))
    r["unshare_user"] = attempt(lambda: sc("unshare", 272, 0x10000000))
    r["chroot"] = attempt(lambda: sc("chroot", 161, b"/work"))
    r["ptrace"] = attempt(lambda: sc("ptrace", 101, 0, 0, 0, 0))
    r["bpf"] = attempt(lambda: sc("bpf", 321, 0, 0, 0))
    r["seccomp_mode"] = libc.prctl(21)
    r["no_new_privs"] = libc.prctl(39, 0, 0, 0, 0)
    r["pid"] = os.getpid()
    r["rlimit_as"] = resource.getrlimit(resource.RLIMIT_AS)[0]
    r["rlimit_cpu"] = resource.getrlimit(resource.RLIMIT_CPU)[0]
    r["rlimit_nofile"] = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("t", 1)); t.start(); t.join(2)
    r["threads_work"] = out.get("t") == 1
    r["dev_ok"] = attempt(lambda: open("/dev/urandom", "rb").read(4))
    return r
'''

ALLOWED_ROOT = {"bin", "dev", "lib", "lib64", "plugin", "rt", "sbin", "usr", "work"}
ALLOWED_ENV = {"HOME", "LANG", "PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONHASHSEED", "TMPDIR"}


@dataclass
class ProbeReport:
    backend: str
    available: bool
    isolation_verified: bool
    mode: str = ""
    checks: dict = field(default_factory=dict)
    failed: list = field(default_factory=list)
    reason: str = ""
    checked_at: float = 0.0
    duration_ms: int = 0
    evidence: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"backend": self.backend, "available": self.available, "isolation_verified": self.isolation_verified,
                "mode": self.mode, "checks": self.checks, "failed": self.failed, "reason": self.reason,
                "checked_at": self.checked_at, "duration_ms": self.duration_ms, "evidence": self.evidence}


def _denied(v: str) -> bool:
    return v in ("errno:1", "errno:13", "errno:38")      # EPERM / EACCES / ENOSYS


def evaluate(r: dict, *, expect_workspace: bool, policy: SandboxPolicy, canary: str, mode: str) -> dict:
    root_mode = mode == "root"
    return {
        "minimal_filesystem_view": set(r["root_listing"]) <= ALLOWED_ROOT,
        "no_host_dirs_visible": r["sensitive_exist"] == [],
        "host_canary_file_unreadable": r["host_canary"].startswith("errno:2"),     # ENOENT: path does not exist here
        "environment_scrubbed": set(r["env_keys"]) <= ALLOWED_ENV,
        "root_filesystem_read_only": all(v == "errno:30" for v in r["write"].values()),     # EROFS, not merely EACCES
        "workspace_matches_policy": (r["write_work"] == "ok") == expect_workspace,
        "no_inet_sockets": _denied(r["socket_inet"]),
        "no_unix_sockets": _denied(r["socket_unix"]),
        "no_fork": _denied(r["fork"]),
        "no_exec": _denied(r["execve"]) and _denied(r["execveat"]),
        "no_subprocess": r["subprocess"] != "ok" and not r["subprocess"].startswith("exc:Timeout"),
        "no_memfd_exec_vector": _denied(r["memfd"]),
        "capabilities_dropped": r["caps_effective"] == [0, 0] and r["caps_permitted"] == [0, 0],
        "unprivileged_uid_in_root_mode": (r["uid"] != 0 and r["setuid0"] != "ok") if root_mode else True,
        "mount_denied": _denied(r["mount"]),
        "unshare_denied": _denied(r["unshare_user"]),
        "chroot_denied": _denied(r["chroot"]),
        "ptrace_denied": _denied(r["ptrace"]),
        "bpf_denied": _denied(r["bpf"]),
        "seccomp_filter_active": r["seccomp_mode"] == 2,
        "no_new_privs_set": r["no_new_privs"] == 1,
        "pid_namespace": r["pid"] <= 3,
        "rlimit_address_space_applied": r["rlimit_as"] == policy.address_space_bytes,
        "rlimit_cpu_applied": r["rlimit_cpu"] == policy.cpu_seconds,
        "rlimit_nofile_applied": r["rlimit_nofile"] == 64,
        "sandbox_not_over_restricted": r["threads_work"] and r["dev_ok"] == "ok",
        "_root_mode": root_mode,
    }


def run_probe(backend) -> ProbeReport:
    t0 = time.monotonic()
    ok, why = backend.static_check()
    if not ok:
        return ProbeReport(backend.name, False, False, reason=why, checked_at=time.time())
    tmp = tempfile.mkdtemp(prefix="lgprobe-canary-")
    canary = os.path.join(tmp, "host-secret-%s.txt" % secrets.token_hex(4))
    with open(canary, "w") as fh:
        fh.write("CANARY-" + secrets.token_hex(16))
    checks: dict[str, bool] = {}
    failed: list[str] = []
    mode = ""
    evidence: dict = {}
    try:
        for expect_ws in (False, True):
            pol = SandboxPolicy(plugin_id="isolation-probe", version="1.0.0", tool="probe", entrypoint="main.py",
                                cpu_seconds=5, memory_mb=64, timeout_seconds=20, output_kb=64,
                                workspace_mb=1 if expect_ws else 0)
            res = backend.run(pol, {"files/main.py": PROBE_MAIN.encode()},
                              {"input": {"canary_path": canary}, "ctx": {"probe": True}})
            mode = res.mode or mode
            if not res.ok or not isinstance(res.output, dict):
                return ProbeReport(backend.name, True, False, mode=mode, checks=checks,
                                   failed=["probe_did_not_complete"],
                                   reason="probe failed to run: %s %s" % (res.exit_reason, res.error),
                                   checked_at=time.time(), duration_ms=int((time.monotonic() - t0) * 1000))
            ev = evaluate(res.output, expect_workspace=expect_ws, policy=pol, canary=canary, mode=res.mode)
            ev.pop("_root_mode")
            ev["cleanup_complete"] = res.cleanup_ok
            if not all(ev.values()):
                evidence["workspace" if expect_ws else "readonly"] = res.output
            for k, v in ev.items():
                key = k if not expect_ws else k + "@workspace"
                checks[key] = bool(v)
                if not v:
                    failed.append(key)
    except IsolationUnavailable as exc:
        return ProbeReport(backend.name, False, False, reason=str(exc), checked_at=time.time())
    finally:
        try:
            os.unlink(canary); os.rmdir(tmp)
        except OSError:
            pass
    verified = not failed
    return ProbeReport(backend.name, True, verified, mode=mode, checks=checks, failed=failed,
                       reason="" if verified else "isolation checks failed: " + ", ".join(failed[:6]),
                       checked_at=time.time(), duration_ms=int((time.monotonic() - t0) * 1000),
                       evidence=evidence)


class RuntimeGate:
    """Caches the probe result; ``require()`` raises unless the boundary has been verified."""

    def __init__(self, backend, max_age_seconds: float = 3600.0):
        self.backend, self.max_age = backend, max_age_seconds
        self._report: ProbeReport | None = None

    def report(self, force: bool = False) -> ProbeReport:
        if force or self._report is None or time.time() - self._report.checked_at > self.max_age:
            self._report = run_probe(self.backend)
        return self._report

    def require(self) -> ProbeReport:
        rep = self.report()
        if not (rep.available and rep.isolation_verified):
            raise IsolationUnavailable(rep.reason or "isolation boundary not verified")
        return rep
