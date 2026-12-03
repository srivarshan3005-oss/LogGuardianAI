"""Linux namespace isolation backend (host side).

Isolation boundary actually enforced (see launcher.py): new mount/pid/net/ipc/uts (+user) namespaces,
tmpfs root with read-only binds, pivot_root, no /proc /sys /etc, empty network namespace, rlimits
(CPU, address space, file size, fds, nproc), all capabilities dropped, unprivileged uid, no_new_privs,
and a seccomp filter (installed by the runner before plugin code is imported).

Nothing here is trusted until ``probe.run_probe`` proves the boundary on *this* host.
"""
from __future__ import annotations

import errno
import json
import os
import platform
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field

from ..archive import validate_entry_name
from .errors import ExecutionFailed, IsolationUnavailable, ProtocolError
from .policy import LOG_CAP_BYTES, LOG_FLOOD_KILL_BYTES, MIB, SandboxPolicy
from .protocol import FrameBuffer, encode_frame

HERE = os.path.dirname(os.path.abspath(__file__))
LAUNCHER = os.path.join(HERE, "launcher.py")
RT_DIR = os.path.join(HERE, "rt")
MAX_SANDBOX_UID_SLOTS = 64
BASE_UID = int(os.environ.get("LG_PLUGIN_SANDBOX_BASE_UID", "3000000"))


@dataclass
class RawResult:
    ok: bool
    output: dict | None = None
    error: str = ""
    exit_reason: str = ""          # completed | plugin_error | timeout | cpu_limit | killed | crashed | protocol | log_flood | setup_failed
    returncode: int | None = None
    logs: str = ""
    logs_truncated: bool = False
    duration_ms: int = 0
    init_pid: int | None = None
    mode: str = ""
    egress_audit: list = field(default_factory=list)
    cleanup_ok: bool = True
    notes: list = field(default_factory=list)


class _UidPool:
    def __init__(self):
        self.lock = threading.Lock()
        self.used: set[int] = set()

    def acquire(self) -> int:
        with self.lock:
            for slot in range(MAX_SANDBOX_UID_SLOTS):
                if slot not in self.used:
                    self.used.add(slot)
                    return slot
        raise ExecutionFailed("too many concurrent sandboxes")

    def release(self, slot: int) -> None:
        with self.lock:
            self.used.discard(slot)


class LinuxNamespaceBackend:
    name = "linux-namespaces"

    def __init__(self, work_root: str | None = None):
        # os.getuid does not exist on Windows; the backend then reports itself unavailable via static_check(), but it must
        # still be constructible so the caller can ask (fail closed with a reason instead of an AttributeError).
        uid = os.getuid() if hasattr(os, "getuid") else 0
        self.work_root = work_root or os.path.join(tempfile.gettempdir(), "lgplugins-%d" % uid)
        self.pool = _UidPool()

    # ------------------------------------------------------------------ availability
    def static_check(self) -> tuple[bool, str]:
        if not sys.platform.startswith("linux"):
            return False, "Linux namespaces are only available on Linux (use WSL2 or the Docker backend on Windows)"
        if platform.machine() != "x86_64":
            return False, "seccomp filter is implemented for x86_64 only"
        if not hasattr(os, "unshare"):
            return False, "Python 3.12+ (os.unshare) is required"
        py = os.path.realpath(getattr(sys, "_base_executable", sys.executable))
        if not py.startswith("/usr/"):
            return False, "base Python interpreter must live under /usr (found %s)" % py
        return True, "ok"

    def _python(self) -> str:
        return os.path.realpath(getattr(sys, "_base_executable", sys.executable))

    # ------------------------------------------------------------------ execution
    def run(self, policy: SandboxPolicy, files: dict[str, bytes], request: dict, egress=None) -> RawResult:
        ok, why = self.static_check()
        if not ok:
            raise IsolationUnavailable(why)
        policy.validate()
        os.makedirs(self.work_root, mode=0o700, exist_ok=True)
        slot = self.pool.acquire()
        base = tempfile.mkdtemp(prefix="sbx-", dir=self.work_root)
        status_r = status_w = -1
        proc = None
        res = RawResult(ok=False)
        t0 = time.monotonic()
        try:
            os.chmod(base, 0o700)
            self._materialize(base, files)
            workspace = policy.workspace_mb * MIB
            cfg = {
                "newroot": os.path.join(base, "newroot"), "payload_dir": os.path.join(base, "payload"),
                "rt_dir": RT_DIR, "python": self._python(),
                "system_dirs": [d for d in ("usr", "lib", "lib64", "bin", "sbin") if os.path.lexists("/" + d)],
                "uid": BASE_UID + slot, "gid": BASE_UID + slot,
                "cpu_seconds": policy.cpu_seconds, "as_bytes": policy.address_space_bytes,
                "fsize_bytes": max(workspace, MIB), "nproc": 32, "workspace_bytes": workspace,
            }
            os.mkdir(str(cfg["newroot"]), 0o755)
            status_r, status_w = os.pipe()
            cfg["status_fd"] = status_w
            proc = subprocess.Popen(
                [sys.executable, "-I", "-S", "-B", LAUNCHER, json.dumps(cfg)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env={}, cwd="/", close_fds=True, pass_fds=(status_w,), start_new_session=True)
            os.close(status_w); status_w = -1
            self._session(proc, status_r, policy, request, egress, res)
        except IsolationUnavailable:
            raise
        except Exception as exc:                       # never leak internals; record safely
            res.ok = False
            res.exit_reason = res.exit_reason or "setup_failed"
            res.error = res.error or "runtime failure: %s" % type(exc).__name__
        finally:
            self._terminate(proc, res)
            for fd in (status_r, status_w):
                if fd >= 0:
                    try: os.close(fd)
                    except OSError: pass
            shutil.rmtree(base, ignore_errors=True)
            res.cleanup_ok = res.cleanup_ok and not os.path.exists(base)
            self.pool.release(slot)
            res.duration_ms = int((time.monotonic() - t0) * 1000)
            if egress is not None:
                res.egress_audit = list(egress.audit)
        return res

    @staticmethod
    def _materialize(base: str, files: dict[str, bytes]) -> None:
        payload = os.path.join(base, "payload")
        os.mkdir(payload, 0o755)
        for name, blob in files.items():
            if not name.startswith("files/"):
                continue
            try:
                validate_entry_name(name)
            except Exception:
                raise ExecutionFailed("unsafe payload path") from None
            dest = os.path.normpath(os.path.join(payload, name))
            if os.path.commonpath([payload, dest]) != payload:
                raise ExecutionFailed("unsafe payload path")
            os.makedirs(os.path.dirname(dest), mode=0o755, exist_ok=True)
            fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "wb") as fh:
                fh.write(blob)

    def _session(self, proc, status_r, policy, request, egress, res: RawResult) -> None:
        max_frame = max(policy.output_bytes, 160 * 1024)
        fb = FrameBuffer(max_frame)
        init = {"type": "init", "tool": policy.tool, "input": request["input"], "ctx": request["ctx"],
                "entrypoint": policy.entrypoint, "max_out": policy.output_bytes}
        outbuf = bytearray(encode_frame(init, 512 * 1024))
        deadline = time.monotonic() + policy.timeout_seconds
        sel = selectors.DefaultSelector()
        for f, tag in ((proc.stdout, "out"), (proc.stderr, "err")):
            os.set_blocking(f.fileno(), False)
            sel.register(f.fileno(), selectors.EVENT_READ, tag)
        os.set_blocking(status_r, False)
        sel.register(status_r, selectors.EVENT_READ, "status")
        os.set_blocking(proc.stdin.fileno(), False)
        stdin_fd = proc.stdin.fileno()
        stdin_reg = False
        logs = bytearray(); log_total = 0
        status_buf = b""
        frame_done_at = None
        open_tags = {"out", "err", "status"}
        stdin_open = True

        def close_stdin():
            nonlocal stdin_open, stdin_reg
            if stdin_reg:
                sel.unregister(stdin_fd); stdin_reg = False
            if stdin_open:
                try: proc.stdin.close()
                except OSError: pass
                stdin_open = False

        while True:
            now = time.monotonic()
            if now >= deadline:
                res.exit_reason, res.error = "timeout", "wall-clock timeout"
                return
            want_write = stdin_open and len(outbuf) > 0
            if want_write and not stdin_reg:
                sel.register(stdin_fd, selectors.EVENT_WRITE, "in"); stdin_reg = True
            elif not want_write and stdin_reg:
                sel.unregister(stdin_fd); stdin_reg = False
            for key, mask in sel.select(timeout=min(0.1, deadline - now)):
                tag = key.data
                if tag == "in":
                    try:
                        n = os.write(stdin_fd, bytes(outbuf[:65536])); del outbuf[:n]
                    except BlockingIOError:
                        pass
                    except OSError:
                        outbuf.clear(); close_stdin()
                    continue
                try:
                    data = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if not data:
                    sel.unregister(key.fd); open_tags.discard(tag)
                    continue
                if tag == "err":
                    log_total += len(data)
                    room = LOG_CAP_BYTES - len(logs)
                    if room > 0:
                        logs.extend(data[:room])
                    else:
                        res.logs_truncated = True
                    if log_total > LOG_FLOOD_KILL_BYTES:
                        res.exit_reason, res.error = "log_flood", "plugin exceeded log volume limit"
                        res.logs = bytes(logs).decode("utf-8", "replace"); return
                elif tag == "status":
                    status_buf += data
                else:   # protocol frames from the plugin
                    try:
                        frames = fb.feed(data)
                    except ProtocolError as exc:
                        res.exit_reason, res.error = "protocol", str(exc); return
                    for fr in frames:
                        t = fr.get("type")
                        if t == "result":
                            res.ok, res.output, res.exit_reason = True, fr.get("output"), "completed"
                            frame_done_at = time.monotonic()
                        elif t == "error":
                            res.ok, res.exit_reason, res.error = False, "plugin_error", str(fr.get("error", ""))[:300]
                            frame_done_at = time.monotonic()
                        elif t == "http":
                            if egress is None or not egress.allowed:
                                reply = {"type": "http_error", "error": "network access is not permitted"}
                            else:
                                egress.timeout = max(1.0, min(8.0, deadline - time.monotonic()))
                                reply = egress.handle(fr)
                            outbuf.extend(encode_frame(reply, 600 * 1024))
                        else:
                            res.exit_reason, res.error = "protocol", "unexpected frame type"; return
            polled = proc.poll()
            if frame_done_at is not None and (polled is not None or time.monotonic() - frame_done_at > 2.0):
                break
            if polled is not None and not (open_tags - {"status"}):
                break
        res.logs = bytes(logs).decode("utf-8", "replace")
        self._read_status(status_r, status_buf, res)

    @staticmethod
    def _read_status(fd, buf, res):
        try:
            while True:
                chunk = os.read(fd, 65536)
                if not chunk: break
                buf += chunk
        except (BlockingIOError, OSError):
            pass
        for line in buf.decode("utf-8", "replace").splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("event") == "init_pid":
                res.init_pid, res.mode = ev.get("pid"), ev.get("mode", "")
            elif ev.get("event") == "error":
                res.notes.append("%s: %s" % (ev.get("stage"), ev.get("msg")))

    def _terminate(self, proc, res: RawResult) -> None:
        if proc is None:
            return
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            res.cleanup_ok = False
        res.returncode = proc.returncode
        for s in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if s: s.close()
            except OSError:
                pass
        # Hunt down the namespace init if it somehow outlived the launcher (PDEATHSIG should prevent it).
        pid = res.init_pid
        if pid:
            for _ in range(40):
                if not os.path.exists("/proc/%d" % pid):
                    break
                if _ == 5:
                    try: os.kill(pid, signal.SIGKILL)
                    except OSError: pass
                time.sleep(0.05)
            else:
                res.cleanup_ok = False
                res.notes.append("namespace init did not exit")
        if not res.exit_reason:
            rc = proc.returncode
            if rc in (128 + signal.SIGXCPU,):
                res.exit_reason, res.error = "cpu_limit", "CPU time limit exceeded"
            elif rc is not None and rc >= 128:
                res.exit_reason, res.error = "killed", "terminated by signal %d" % (rc - 128)
            elif res.notes:
                res.exit_reason, res.error = "setup_failed", "; ".join(res.notes)[:300]
            else:
                res.exit_reason, res.error = "crashed", "exited with code %s without a result" % rc
        elif res.exit_reason == "plugin_error" and proc.returncode == 128 + signal.SIGXCPU:
            res.exit_reason = "cpu_limit"
