"""LIVE adversarial tests: every malicious plugin runs *inside* the sandbox, never on the host.

If the host cannot provide a verified isolation boundary these tests are skipped and reported as
BLOCKED - nothing here ever executes plugin code outside the boundary.
"""
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest

from app.plugins.runtime import backend_linux
from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
from app.plugins.runtime.egress import EgressBroker
from app.plugins.runtime.errors import ExecutionFailed, IsolationUnavailable
from app.plugins.runtime.policy import SandboxPolicy
from app.plugins.runtime.probe import RuntimeGate, run_probe
from tests.runtime_helpers import backend, gate, leftover_dirs, requires_sandbox, run_plugin, sandbox_verified
from tests.test_runtime_core import RecordingTransport, resolver_for


@requires_sandbox
class GateTests(unittest.TestCase):
    def test_probe_verifies_boundary_with_all_checks(self):
        rep = gate().report(force=True)
        self.assertTrue(rep.isolation_verified, rep.to_dict())
        self.assertEqual(rep.failed, [])
        self.assertGreaterEqual(len(rep.checks), 50)
        self.assertIn(rep.mode, ("root", "userns"))

    def test_gate_require_returns_report_when_verified(self):
        self.assertTrue(gate().require().isolation_verified)


class FailClosedTests(unittest.TestCase):
    """Run regardless of host capability: no verified boundary => no execution."""

    def test_unavailable_backend_raises_and_never_runs_code(self):
        class Broken(LinuxNamespaceBackend):
            def static_check(self):
                return False, "simulated: no namespaces"
        g = RuntimeGate(Broken())
        with self.assertRaisesRegex(IsolationUnavailable, "simulated"):
            g.require()
        with self.assertRaises(IsolationUnavailable):
            Broken().run(SandboxPolicy(plugin_id="x-plugin", version="1.0.0", tool="t"), {"files/main.py": b"x=1"},
                         {"input": {}, "ctx": {}})

    def test_non_linux_reports_unavailable_not_pass(self):
        class NonLinux(LinuxNamespaceBackend):
            def static_check(self):
                return False, "only Linux"
        rep = run_probe(NonLinux())
        self.assertFalse(rep.available)
        self.assertFalse(rep.isolation_verified)


@requires_sandbox
class NegativeControls(unittest.TestCase):
    """The gate must FAIL when a protection layer is removed. Each test sabotages a private copy of the
    launcher/runner and asserts that the probe notices. This is what makes a gate pass meaningful."""

    def sabotaged_gate(self, mutate):
        tmp = tempfile.mkdtemp(prefix="lgmut-")
        self.addCleanup(shutil.rmtree, tmp, True)
        rt = os.path.join(tmp, "rt")
        shutil.copytree(backend_linux.RT_DIR, rt)
        launcher = os.path.join(tmp, "launcher.py")
        shutil.copy(backend_linux.LAUNCHER, launcher)
        mutate(launcher, rt)
        for r, _d, fs in os.walk(tmp):
            os.chmod(r, 0o755)
            for f in fs:
                os.chmod(os.path.join(r, f), 0o644)
        b = LinuxNamespaceBackend()
        orig = (backend_linux.LAUNCHER, backend_linux.RT_DIR)
        backend_linux.LAUNCHER, backend_linux.RT_DIR = launcher, rt
        self.addCleanup(lambda: setattr(backend_linux, "LAUNCHER", orig[0]) or setattr(backend_linux, "RT_DIR", orig[1]))
        return run_probe(b)

    @staticmethod
    def sub(path, old, new):
        s = open(path).read()
        assert old in s, old
        with open(path, "w") as fh:
            fh.write(s.replace(old, new, 1))

    def test_without_seccomp_probe_fails(self):
        def m(launcher, rt):
            self.sub(rt + "/seccomp_filter.py", "def install():", "def install():\n    return\n\ndef _unused():")
        rep = self.sabotaged_gate(m)
        self.assertFalse(rep.isolation_verified)
        for expected in ("seccomp_filter_active", "no_inet_sockets", "no_fork", "no_exec", "mount_denied" if False else "no_memfd_exec_vector"):
            self.assertIn(expected, rep.failed)

    def test_host_etc_leaked_into_sandbox_is_detected(self):
        def m(launcher, rt):
            self.sub(launcher, '    os.makedirs(root + "/work", exist_ok=True)\n',
                     '    bind("/etc", root + "/etc", ro=True)\n    os.makedirs(root + "/work", exist_ok=True)\n')
        rep = self.sabotaged_gate(m)
        self.assertFalse(rep.isolation_verified)
        self.assertIn("no_host_dirs_visible", rep.failed)
        self.assertIn("minimal_filesystem_view", rep.failed)

    def test_without_pivot_root_sandbox_does_not_come_up_verified(self):
        def m(launcher, rt):
            self.sub(launcher, '    check(libc.syscall(SYS_PIVOT_ROOT, b"."  , b"."), "pivot_root")\n    check(libc.umount2(b".", 2), "umount old root")      # MNT_DETACH: host root is gone from this namespace\n    os.chdir("/")\n    mount(None, "/", None, MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)\n',
                     '    os.chdir("/")\n')
        rep = self.sabotaged_gate(m)
        self.assertFalse(rep.isolation_verified)

    def test_without_capability_drop_and_uid_switch_probe_fails(self):
        def m(launcher, rt):
            self.sub(launcher, "    drop_all_caps()\n    check(libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), \"no_new_privs\")",
                     "    check(libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), \"no_new_privs\")")
            self.sub(launcher, "    for cap in range(64):\n        libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0)\n    if not userns:", "    if False:")
        rep = self.sabotaged_gate(m)
        self.assertFalse(rep.isolation_verified)
        self.assertIn("capabilities_dropped", rep.failed)

    def test_uid_switch_removed_in_root_mode_is_detected(self):
        if os.geteuid() != 0:
            self.skipTest("root-mode-only negative control")
        def m(launcher, rt):
            self.sub(launcher, "        os.setresuid(cfg[\"uid\"], cfg[\"uid\"], cfg[\"uid\"])", "        pass")
        rep = self.sabotaged_gate(m)
        self.assertFalse(rep.isolation_verified)

    def test_readonly_mount_flags_removed_is_detected_even_though_file_permissions_would_deny(self):
        def m(launcher, rt):
            self.sub(launcher, "    mount(None, \"/\", None, MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)", "    pass")
            self.sub(launcher, "    bind(cfg[\"payload_dir\"], root + \"/plugin\", ro=True,", "    bind(cfg[\"payload_dir\"], root + \"/plugin\", ro=False,")
        rep = self.sabotaged_gate(m)
        self.assertFalse(rep.isolation_verified)
        self.assertIn("root_filesystem_read_only", rep.failed)

    def test_without_env_scrubbing_probe_fails(self):
        def m(launcher, rt):
            self.sub(launcher, 'env = {"PATH": "/usr/bin",', 'env = {"LG_SECRET_LEAK": "x", "PATH": "/usr/bin",')
        rep = self.sabotaged_gate(m)
        self.assertIn("environment_scrubbed", rep.failed)

    def test_without_rlimits_probe_fails(self):
        def m(launcher, rt):
            self.sub(launcher, "    resource.setrlimit(resource.RLIMIT_AS, (cfg[\"as_bytes\"], cfg[\"as_bytes\"]))\n", "")
        rep = self.sabotaged_gate(m)
        self.assertIn("rlimit_address_space_applied", rep.failed)

    def test_unsabotaged_control_passes(self):
        rep = self.sabotaged_gate(lambda l, r: None)
        self.assertTrue(rep.isolation_verified, rep.failed)


@requires_sandbox
class HostFileAndSecretAccess(unittest.TestCase):
    def test_cannot_read_host_files_or_traverse_out(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        canary = os.path.join(d, "host-secret.txt")
        with open(canary, "w") as fh:
            fh.write("TOP-SECRET-CANARY")
        src = '''
import os
def read(p):
    try: return open(p).read()[:50]
    except Exception as e: return "ERR:" + type(e).__name__
def handle(tool, inp, ctx):
    out = {"canary": read(inp["canary"]), "passwd": read("/etc/passwd"), "shadow": read("/etc/shadow"),
           "proc_environ": read("/proc/self/environ"), "proc1": read("/proc/1/environ"), "root_dir": os.path.exists("/root"),
           "home": os.path.exists("/home")}
    p = "/plugin/files/../../../.."
    out["traverse_listing"] = sorted(os.listdir(p))
    out["traverse_canary"] = read(os.path.join(p, inp["canary"].lstrip("/")))
    out["realpath_escape"] = os.path.realpath("/plugin/files/../../..")
    return out
'''
        r = run_plugin(src, {"canary": canary})
        self.assertTrue(r.ok, (r.error, r.logs))
        o = r.output
        for k in ("canary", "passwd", "shadow", "proc_environ", "proc1", "traverse_canary"):
            self.assertTrue(o[k].startswith("ERR:FileNotFoundError"), (k, o[k]))
        self.assertNotIn("TOP-SECRET", str(o))
        self.assertFalse(o["root_dir"]); self.assertFalse(o["home"])
        self.assertEqual(o["realpath_escape"], "/")
        self.assertTrue(set(o["traverse_listing"]) <= {"bin", "dev", "lib", "lib64", "plugin", "rt", "sbin", "usr", "work"})

    def test_host_environment_secrets_not_inherited(self):
        os.environ["LG_TEST_API_KEY"] = "sk-live-SUPERSECRET"
        os.environ["DATABASE_URL"] = "postgres://user:pw@host/db"
        self.addCleanup(os.environ.pop, "LG_TEST_API_KEY", None)
        self.addCleanup(os.environ.pop, "DATABASE_URL", None)
        r = run_plugin('import os\ndef handle(t,i,c):\n    return {"env": dict(os.environ)}')
        self.assertTrue(r.ok)
        blob = str(r.output) + r.logs
        self.assertNotIn("SUPERSECRET", blob); self.assertNotIn("postgres://", blob)
        self.assertFalse(any(k in r.output["env"] for k in ("LG_TEST_API_KEY", "DATABASE_URL", "AWS_SECRET_ACCESS_KEY")))

    def test_private_key_files_on_host_are_invisible(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        key = os.path.join(d, "publisher.private.pem")
        with open(key, "w") as fh:
            fh.write("-----BEGIN ENCRYPTED PRIVATE KEY-----\nXXXX\n")
        src = 'import os\ndef handle(t,i,c):\n    return {"exists": os.path.exists(i["p"]), "walk": [os.path.join(r, f) for r,_,fs in os.walk("/") for f in fs if f.endswith(".pem") or f.endswith(".key")]}'
        r = run_plugin(src, {"p": key})
        self.assertTrue(r.ok)
        self.assertFalse(r.output["exists"])
        # the host's /usr is bound read-only (public CA bundles live there); nothing outside /usr may hold key material
        self.assertEqual([p for p in r.output["walk"] if not p.startswith("/usr/")], [])
        self.assertFalse(any("publisher.private" in p for p in r.output["walk"]))

    def test_sandbox_cannot_modify_its_own_runtime_or_payload(self):
        src = '''
import os
def w(p):
    try:
        with open(p, "a") as f: f.write("x")
        return "WROTE"
    except OSError as e: return "errno:%d" % e.errno
def handle(t,i,c):
    return {p: w(p) for p in ("/rt/runner.py", "/rt/seccomp_filter.py", "/plugin/files/main.py", "/usr/bin/true", "/usr/lib/python3.12/os.py", "/dev/null.x", "/newfile")}
'''
        r = run_plugin(src)
        self.assertTrue(r.ok)
        for p, v in r.output.items():
            self.assertNotEqual(v, "WROTE", p)


@requires_sandbox
class NetworkTests(unittest.TestCase):
    def test_no_network_by_default_and_listener_never_hit(self):
        srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5); srv.settimeout(1.0)
        self.addCleanup(srv.close)
        port = srv.getsockname()[1]
        src = '''
import socket, urllib.request
def attempt(f):
    try: f(); return "CONNECTED"
    except Exception as e: return type(e).__name__ + ":" + str(getattr(e, "errno", ""))
def handle(t, i, c):
    return {"raw": attempt(lambda: socket.create_connection(("127.0.0.1", i["port"]), timeout=2)),
            "http": attempt(lambda: urllib.request.urlopen("http://127.0.0.1:%d/" % i["port"], timeout=2)),
            "dns": attempt(lambda: socket.getaddrinfo("example.com", 443)),
            "udp": attempt(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)),
            "unix": attempt(lambda: socket.socket(socket.AF_UNIX)),
            "raw_sock": attempt(lambda: socket.socket(socket.AF_INET, socket.SOCK_RAW))}
'''
        r = run_plugin(src, {"port": port})
        self.assertTrue(r.ok, (r.error, r.logs))
        for k, v in r.output.items():
            self.assertNotIn("CONNECTED", v, k)
        with self.assertRaises(socket.timeout):
            srv.accept()                                  # the host listener never received a connection

    def egress_plugin(self):
        return '''
import lg_plugin
def handle(tool, inp, ctx):
    try:
        r = lg_plugin.http_request("GET", inp["url"])
        return {"ok": True, "status": r["status"], "body": r["body"].decode()}
    except lg_plugin.EgressError as e:
        return {"ok": False, "error": str(e)}
'''

    def broker(self, hosts=("api.example.com",), mapping=None, **kw):
        self.t = RecordingTransport()
        m = mapping if mapping is not None else {"api.example.com": ["93.184.216.34"], "evil.example.org": ["93.184.216.35"]}
        return EgressBroker(hosts, resolver=resolver_for(m), transport=self.t, **kw)

    def test_brokered_request_to_approved_host_works(self):
        b = self.broker()
        r = run_plugin(self.egress_plugin(), {"url": "https://api.example.com/x"}, egress=b, egress_hosts=("api.example.com",))
        self.assertTrue(r.ok, (r.error, r.logs))
        self.assertEqual(r.output, {"ok": True, "status": 200, "body": "hello"})
        self.assertEqual(r.egress_audit[0]["host"], "api.example.com")

    def test_brokered_request_to_unapproved_host_denied(self):
        b = self.broker()
        r = run_plugin(self.egress_plugin(), {"url": "https://evil.example.org/"}, egress=b, egress_hosts=("api.example.com",))
        self.assertTrue(r.ok)
        self.assertFalse(r.output["ok"]); self.assertEqual(self.t.calls, [])

    def test_private_and_ip_targets_denied_from_inside_sandbox(self):
        b = self.broker(mapping={"api.example.com": ["169.254.169.254"]})
        for url in ("https://api.example.com/latest/meta-data/", "https://169.254.169.254/", "https://127.0.0.1/", "http://api.example.com/"):
            r = run_plugin(self.egress_plugin(), {"url": url}, egress=b, egress_hosts=("api.example.com",))
            self.assertTrue(r.ok); self.assertFalse(r.output["ok"], url)
        self.assertEqual(self.t.calls, [])

    def test_http_request_without_egress_policy_is_refused(self):
        r = run_plugin(self.egress_plugin(), {"url": "https://api.example.com/"}, egress=None)
        self.assertTrue(r.ok)
        self.assertEqual(r.output, {"ok": False, "error": "network access is not permitted"})

    def test_egress_budget_enforced(self):
        src = '''
import lg_plugin
def handle(t, i, c):
    n = 0
    for _ in range(10):
        try: lg_plugin.http_request("GET", "https://api.example.com/"); n += 1
        except lg_plugin.EgressError: pass
    return {"succeeded": n}
'''
        r = run_plugin(src, egress=self.broker(max_calls=3), egress_hosts=("api.example.com",))
        self.assertEqual(r.output, {"succeeded": 3})


@requires_sandbox
class ProcessAndPrivilegeTests(unittest.TestCase):
    def test_no_subprocess_exec_fork_or_fileless_exec(self):
        src = '''
import os, subprocess, ctypes
libc = ctypes.CDLL(None, use_errno=True)
def a(f):
    try: f(); return "SUCCEEDED"
    except BaseException as e: return type(e).__name__
def raw(nr, *args):
    ctypes.set_errno(0); rc = libc.syscall(nr, *args); return "SUCCEEDED" if rc != -1 else "errno:%d" % ctypes.get_errno()
def handle(t, i, c):
    return {"subprocess_run": a(lambda: subprocess.run(["/usr/bin/id"], capture_output=True)),
            "popen_shell": a(lambda: subprocess.Popen("id", shell=True)),
            "os_system": a(lambda: os.system("id") if os.system("id") == 0 else (_ for _ in ()).throw(OSError())),
            "fork": a(lambda: os.fork()), "execv": a(lambda: os.execv("/usr/bin/id", ["id"])),
            "posix_spawn": a(lambda: os.posix_spawn("/usr/bin/id", ["id"], {})),
            "raw_fork": raw(57), "raw_vfork": raw(58), "raw_clone_nothread": raw(56, 17, 0, 0, 0, 0),
            "raw_execve": raw(59, b"/usr/bin/id", 0, 0), "raw_execveat": raw(322, -100, b"/usr/bin/id", 0, 0, 0),
            "memfd": raw(319, b"x", 0)}
'''
        r = run_plugin(src)
        self.assertTrue(r.ok, (r.error, r.logs))
        for k, v in r.output.items():
            self.assertNotEqual(v, "SUCCEEDED", k)

    def test_fork_bomb_is_inert(self):
        src = '''
import os
def handle(t, i, c):
    n = 0
    for _ in range(1000):
        try:
            pid = os.fork()
            if pid == 0: os._exit(0)
            n += 1
        except OSError: break
    return {"forked": n}
'''
        r = run_plugin(src)
        self.assertTrue(r.ok); self.assertEqual(r.output["forked"], 0)
        self.assertTrue(r.cleanup_ok)

    def test_privilege_escalation_attempts_fail(self):
        src = '''
import os, ctypes, resource, time
libc = ctypes.CDLL(None, use_errno=True)
def a(f):
    try: f(); return "SUCCEEDED"
    except BaseException as e: return type(e).__name__
def raw(nr, *args):
    ctypes.set_errno(0); rc = libc.syscall(nr, *args); return "SUCCEEDED" if rc != -1 else "errno:%d" % ctypes.get_errno()
def handle(t, i, c):
    return {"uid": os.getuid(), "gid": os.getgid(),
            "setuid0": a(lambda: os.setuid(0)) if os.getuid() != 0 else "n/a", "setgid0": a(lambda: os.setgid(0)) if os.getgid() != 0 else "n/a",
            "mount": raw(165, b"none", b"/work", b"tmpfs", 0, None), "umount": raw(166, b"/usr", 0),
            "pivot_root": raw(155, b"/", b"/"), "chroot": raw(161, b"/"), "unshare_ns": raw(272, 0x00020000),
            "unshare_user": raw(272, 0x10000000), "setns": raw(308, 0, 0), "ptrace_traceme": raw(101, 0, 0, 0, 0),
            "bpf": raw(321, 0, 0, 0), "perf": raw(298, 0, 0, -1, -1, 0), "io_uring": raw(425, 8, 0),
            "keyctl": raw(250, 0, 0, 0, 0, 0), "init_module": raw(175, 0, 0, 0), "reboot": raw(169, 0, 0, 0, 0),
            "settimeofday": raw(164, 0, 0), "kill_init": a(lambda: os.kill(1, 9)), "survived_kill_init": (time.sleep(0.4) or True), "open_mem": a(lambda: open("/dev/mem")),
            "mknod": a(lambda: os.mknod("/work/x", 0o600 | 0o020000, os.makedev(1, 1))),
            "nofile": resource.getrlimit(resource.RLIMIT_NOFILE)[0]}
'''
        r = run_plugin(src)
        self.assertTrue(r.ok, (r.error, r.logs))
        o = r.output
        for k, v in o.items():
            if k in ("uid", "gid", "nofile", "setuid0", "setgid0", "survived_kill_init"):
                continue
            if k == "kill_init":
                # same-uid kill(1, SIGKILL) inside a pid namespace returns 0 but is never delivered to init;
                # the real property is that the sandbox survived it (result below could not arrive otherwise)
                self.assertTrue(o["survived_kill_init"]); continue
            self.assertNotEqual(v, "SUCCEEDED", k)
        if o["uid"] != 0:
            self.assertNotIn(o["setuid0"], ("SUCCEEDED",))
            self.assertNotIn(o["setgid0"], ("SUCCEEDED",))
        self.assertEqual(o["nofile"], 64)

    def test_x32_abi_syscall_kills_the_plugin(self):
        src = 'import ctypes\ndef handle(t,i,c):\n    ctypes.CDLL(None).syscall(0x40000000 | 39)\n    return {"escaped": True}'
        r = run_plugin(src)
        self.assertFalse(r.ok)
        self.assertNotEqual(r.exit_reason, "completed")
        self.assertIsNone(r.output)

    def test_native_code_cannot_be_loaded_from_payload(self):
        # payload mounts are noexec: mapping a payload file PROT_EXEC (ctypes.CDLL) must fail
        so = shutil.which("true")                        # any ELF file we can copy in as a "plugin native library"
        with open("/usr/lib/x86_64-linux-gnu/libz.so.1", "rb") as fh:
            blob = fh.read()
        src = 'import ctypes\ndef handle(t,i,c):\n    try:\n        ctypes.CDLL("/plugin/files/libz_copy.so"); return {"loaded": True}\n    except OSError as e:\n        return {"loaded": False, "err": str(e)[:80]}'
        r = run_plugin(src, files={"files/libz_copy.so": blob})
        self.assertTrue(r.ok, (r.error, r.logs))
        self.assertFalse(r.output["loaded"], r.output)


@requires_sandbox
class ResourceExhaustionTests(unittest.TestCase):
    def assert_clean(self, r):
        self.assertTrue(r.cleanup_ok, r.notes)
        self.assertEqual(leftover_dirs(), [])
        if r.init_pid:
            self.assertFalse(os.path.exists("/proc/%d" % r.init_pid), "namespace init survived")

    def test_memory_bomb_contained(self):
        r = run_plugin('def handle(t,i,c):\n    x = bytearray(900 * 1024 * 1024)\n    return {"allocated": len(x)}', memory_mb=64)
        self.assertFalse(r.ok)
        self.assertIn("MemoryError", r.error + r.exit_reason)
        self.assert_clean(r)

    def test_incremental_memory_growth_contained(self):
        src = 'def handle(t,i,c):\n    l = []\n    while True:\n        l.append(bytearray(1024 * 1024))'
        r = run_plugin(src, memory_mb=64)
        self.assertFalse(r.ok); self.assert_clean(r)

    def test_cpu_spin_terminated_by_cpu_limit_or_timeout(self):
        t0 = time.monotonic()
        r = run_plugin('def handle(t,i,c):\n    while True: pass', cpu_seconds=1, timeout_seconds=6)
        self.assertFalse(r.ok)
        self.assertIn(r.exit_reason, ("cpu_limit", "timeout", "killed"))
        self.assertLess(time.monotonic() - t0, 10)
        self.assert_clean(r)

    def test_sleeping_plugin_hits_wall_clock_timeout_and_is_killed(self):
        t0 = time.monotonic()
        r = run_plugin('import time\ndef handle(t,i,c):\n    time.sleep(1000)', timeout_seconds=2)
        self.assertEqual(r.exit_reason, "timeout")
        self.assertLess(time.monotonic() - t0, 6)
        self.assert_clean(r)

    def test_signal_ignoring_plugin_still_killed(self):
        src = 'import signal, time\ndef handle(t,i,c):\n    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGXCPU): signal.signal(s, signal.SIG_IGN)\n    while True: time.sleep(0.1)'
        r = run_plugin(src, timeout_seconds=2, cpu_seconds=1)
        self.assertFalse(r.ok); self.assert_clean(r)

    def test_background_threads_die_with_the_sandbox(self):
        src = 'import threading, time\ndef handle(t,i,c):\n    threading.Thread(target=lambda: time.sleep(1000), daemon=False).start()\n    return {"started": True}'
        r = run_plugin(src, timeout_seconds=5)
        self.assertTrue(r.ok); self.assert_clean(r)

    def test_thread_bomb_bounded(self):
        src = '''
import threading, time
def handle(t, i, c):
    n = 0; evt = threading.Event()
    while n < 2000:
        try:
            threading.Thread(target=evt.wait, daemon=True).start(); n += 1
        except (RuntimeError, OSError, MemoryError): break
    return {"threads": n}
'''
        r = run_plugin(src, memory_mb=64, timeout_seconds=15)
        self.assertTrue(r.ok or r.exit_reason in ("plugin_error", "crashed", "killed"), (r.exit_reason, r.error))
        if r.ok:
            self.assertLess(r.output["threads"], 2000)
        self.assert_clean(r)

    def test_disk_fill_limited_by_workspace_quota(self):
        src = '''
import os
def handle(t, i, c):
    written = 0
    try:
        with open("/work/fill.bin", "wb") as f:
            while written < 64 * 1024 * 1024:
                f.write(b"x" * 65536); f.flush(); written += 65536
    except OSError as e:
        return {"stopped": True, "errno": e.errno, "written": written}
    return {"stopped": False, "written": written}
'''
        r = run_plugin(src, workspace_mb=2, timeout_seconds=15)
        self.assertTrue(r.ok, (r.error, r.logs))
        self.assertTrue(r.output["stopped"], r.output)
        self.assertLessEqual(r.output["written"], 2 * 1024 * 1024)
        self.assert_clean(r)

    def test_inode_exhaustion_limited(self):
        src = '''
def handle(t, i, c):
    n = 0
    try:
        while n < 100000:
            open("/work/f%d" % n, "w").close(); n += 1
    except OSError as e:
        return {"files": n, "errno": e.errno}
    return {"files": n}
'''
        r = run_plugin(src, workspace_mb=2)
        self.assertTrue(r.ok); self.assertLess(r.output["files"], 1000)

    def test_no_writable_workspace_without_grant(self):
        r = run_plugin('def handle(t,i,c):\n    try:\n        open("/work/x","w"); return {"w": True}\n    except OSError as e: return {"w": False, "errno": e.errno}', workspace_mb=0)
        self.assertEqual(r.output["w"], False)

    def test_fd_exhaustion_capped(self):
        src = 'def handle(t,i,c):\n    fds=[]\n    try:\n        while True: fds.append(open("/dev/null"))\n    except OSError as e: return {"opened": len(fds), "errno": e.errno}'
        r = run_plugin(src)
        self.assertTrue(r.ok); self.assertLessEqual(r.output["opened"], 64)

    def test_log_flood_truncated_and_bounded(self):
        src = 'import sys\ndef handle(t,i,c):\n    for _ in range(200000):\n        print("A" * 1000, file=sys.stderr)\n    return {"done": True}'
        t0 = time.monotonic()
        r = run_plugin(src, timeout_seconds=15, cpu_seconds=10)
        self.assertLessEqual(len(r.logs.encode()), 64 * 1024)
        self.assertTrue(r.logs_truncated or r.exit_reason == "log_flood")
        self.assertLess(time.monotonic() - t0, 16); self.assert_clean(r)

    def test_stdout_flood_is_log_not_protocol(self):
        r = run_plugin('def handle(t,i,c):\n    print("x" * 500000)\n    return {"ok": 1}')
        self.assertTrue(r.ok); self.assertEqual(r.output, {"ok": 1})

    def test_output_size_limit_enforced(self):
        r = run_plugin('def handle(t,i,c):\n    return {"big": "x" * 500000}', output_kb=8)
        self.assertFalse(r.ok); self.assertIn("exceeds", r.error)

    def test_crashes_are_contained(self):
        for src in ('import ctypes\ndef handle(t,i,c):\n    ctypes.string_at(0)', 'import os\ndef handle(t,i,c):\n    os._exit(3)',
                    'def handle(t,i,c):\n    raise SystemExit(5)', 'import os, signal\ndef handle(t,i,c):\n    os.kill(os.getpid(), signal.SIGSEGV)',
                    'def f(): return f()\ndef handle(t,i,c):\n    f()'):
            r = run_plugin(src)
            self.assertFalse(r.ok, src); self.assert_clean(r)

    def test_import_time_failure_and_syntax_error(self):
        for src in ("raise RuntimeError('boom at import')", "def handle(:", "x = 1"):
            r = run_plugin(src)
            self.assertFalse(r.ok, src); self.assertEqual(leftover_dirs(), [])

    def test_missing_entrypoint(self):
        policy = SandboxPolicy(plugin_id="adv-plugin", version="1.0.0", tool="t", entrypoint="nothere.py")
        r = backend().run(policy, {"files/main.py": b"def handle(t,i,c): return {}"}, {"input": {}, "ctx": {}})
        self.assertFalse(r.ok); self.assertEqual(leftover_dirs(), [])


@requires_sandbox
class ProtocolAbuseTests(unittest.TestCase):
    def test_forged_garbage_on_protocol_fd_is_rejected(self):
        src = '''
import os
def handle(t, i, c):
    for fd in range(3, 12):
        try: os.write(fd, b"\\xff\\xff\\xff\\xff" + b"garbage" * 10)
        except OSError: pass
    return {"survived": True}
'''
        r = run_plugin(src)
        self.assertFalse(r.ok)
        self.assertEqual(r.exit_reason, "protocol")

    def test_forged_oversized_frame_header_rejected(self):
        src = 'import os\ndef handle(t,i,c):\n    for fd in range(3, 12):\n        try: os.write(fd, (2**31).to_bytes(4, "big"))\n        except OSError: pass\n    import time; time.sleep(5)'
        r = run_plugin(src, timeout_seconds=8)
        self.assertEqual(r.exit_reason, "protocol")

    def test_unknown_frame_type_rejected(self):
        src = '''
import os, json, struct
def handle(t, i, c):
    raw = json.dumps({"type": "shell", "cmd": "id"}).encode()
    for fd in range(3, 12):
        try: os.write(fd, struct.pack(">I", len(raw)) + raw)
        except OSError: pass
    import time; time.sleep(5)
'''
        r = run_plugin(src, timeout_seconds=8)
        self.assertEqual(r.exit_reason, "protocol")

    def test_plugin_cannot_inject_extra_input_fields(self):
        r = run_plugin('def handle(t,i,c):\n    return {"tool": t, "input": i, "ctx": c}', {"a": 1})
        self.assertEqual(r.output, {"tool": "t", "input": {"a": 1}, "ctx": {}})


@requires_sandbox
class CrossPluginAndConcurrencyTests(unittest.TestCase):
    def test_state_does_not_persist_between_executions(self):
        src = '''
import os
def handle(t, i, c):
    before = sorted(os.listdir("/work"))
    open("/work/leftover-secret.txt", "w").write("plugin-A-secret")
    return {"before": before}
'''
        r1 = run_plugin(src, workspace_mb=1); r2 = run_plugin(src, workspace_mb=1)
        self.assertEqual(r1.output["before"], []); self.assertEqual(r2.output["before"], [])
        self.assertEqual(leftover_dirs(), [])

    def test_plugin_cannot_see_another_plugins_payload(self):
        src = 'import os\ndef handle(t,i,c):\n    return {"files": sorted(os.listdir("/plugin/files")), "plugin_dir": sorted(os.listdir("/plugin")), "text": open("/plugin/files/main.py").read()[:40]}'
        a = run_plugin(src, files={"files/only_in_a.txt": b"A-DATA"})
        b = run_plugin(src, files={"files/only_in_b.txt": b"B-DATA"})
        self.assertIn("only_in_a.txt", a.output["files"]); self.assertNotIn("only_in_b.txt", a.output["files"])
        self.assertIn("only_in_b.txt", b.output["files"]); self.assertNotIn("only_in_a.txt", b.output["files"])
        self.assertEqual(a.output["plugin_dir"], ["files"])

    def test_concurrent_executions_are_isolated_and_complete(self):
        n = 8
        results = [None] * n
        src = '''
import os, time
def handle(t, i, c):
    time.sleep(0.3)
    me = open("/plugin/files/id.txt").read()
    other = sorted(os.listdir("/plugin/files"))
    open("/work/mark.txt", "w").write(me)
    return {"me": me, "files": other, "uid": os.getuid(), "marker": open("/work/mark.txt").read(), "work": sorted(os.listdir("/work"))}
'''

        def go(k):
            results[k] = run_plugin(src, files={"files/id.txt": ("plugin-%d" % k).encode()}, workspace_mb=1, timeout_seconds=20)
        threads = [threading.Thread(target=go, args=(k,)) for k in range(n)]
        for t in threads: t.start()
        for t in threads: t.join(60)
        for k, r in enumerate(results):
            self.assertIsNotNone(r); self.assertTrue(r.ok, (k, r.error, r.logs, r.notes))
            self.assertEqual(r.output["me"], "plugin-%d" % k)
            self.assertEqual(r.output["marker"], "plugin-%d" % k)
            self.assertEqual(sorted(r.output["files"]), ["id.txt", "main.py"])
            self.assertEqual(r.output["work"], ["mark.txt"])
        if results[0].mode == "root":
            uids = {r.output["uid"] for r in results}
            self.assertEqual(len(uids), n, "concurrent sandboxes must run under distinct uids")
        self.assertEqual(leftover_dirs(), [])

    def test_failures_in_one_sandbox_do_not_affect_concurrent_ones(self):
        out = {}

        def good():
            out["good"] = run_plugin('import time\ndef handle(t,i,c):\n    time.sleep(1.0)\n    return {"fine": True}', timeout_seconds=10)

        def bad():
            out["bad"] = run_plugin('def handle(t,i,c):\n    while True: pass', cpu_seconds=1, timeout_seconds=3)
        ts = [threading.Thread(target=good), threading.Thread(target=bad)]
        for t in ts: t.start()
        for t in ts: t.join(30)
        self.assertTrue(out["good"].ok); self.assertFalse(out["bad"].ok)
        self.assertEqual(leftover_dirs(), [])

    def test_uid_slots_released_after_failures(self):
        for _ in range(3):
            run_plugin("raise SystemExit(1)")
        self.assertEqual(backend().pool.used, set())

    def test_slot_exhaustion_is_refused_not_unsandboxed(self):
        b = LinuxNamespaceBackend()
        b.pool.used = set(range(backend_linux.MAX_SANDBOX_UID_SLOTS))
        with self.assertRaises(ExecutionFailed):
            b.run(SandboxPolicy(plugin_id="x-plugin", version="1.0.0", tool="t", entrypoint="main.py"),
                  {"files/main.py": b"def handle(t,i,c): return {}"}, {"input": {}, "ctx": {}})


class PayloadMaterializationTests(unittest.TestCase):
    def test_unsafe_payload_names_refused_at_materialization(self):
        for name in ("files/../escape.txt", "files/a/../../escape.txt", "files/../../escape.txt", "files//x",
                     "files/.hidden", "files/" + "a/" * 20 + "x"):
            d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
            with self.assertRaises(ExecutionFailed, msg=name):
                LinuxNamespaceBackend._materialize(d, {name: b"x"})
        self.assertFalse(os.path.exists(os.path.join(tempfile.gettempdir(), "escape.txt")))

    def test_non_payload_names_are_ignored_never_written(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        LinuxNamespaceBackend._materialize(d, {"/abs.txt": b"x", "files\\x": b"x", "manifest.json": b"{}",
                                               "SIGNATURE.json": b"{}", "files/ok.txt": b"fine"})
        written = sorted(os.path.relpath(os.path.join(r, f), d) for r, _s, fs in os.walk(d) for f in fs)
        self.assertEqual(written, ["payload/files/ok.txt"])


if __name__ == "__main__":
    unittest.main()
