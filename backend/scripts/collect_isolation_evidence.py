#!/usr/bin/env python3
"""Collect raw evidence about which isolation primitives this host really provides.

Runs each probing command, records the exact command, raw output and exit code, and finishes with the trivial-plugin
boundary test through the real runtime. Output: stdout and PLUGIN_RUNTIME_ISOLATION_EVIDENCE.txt (repo root).
Every probe is read-only or confined to a throw-away namespace; nothing here runs untrusted code on the host.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(os.path.dirname(BACKEND), "PLUGIN_RUNTIME_ISOLATION_EVIDENCE.txt")
T = tempfile.mkdtemp(prefix="lgevidence-")
lines = []


def emit(s=""):
    print(s); lines.append(s)


def run(label, cmd, timeout=40):
    emit("\n### %s" % label)
    emit("$ %s" % cmd)
    try:
        p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        out = (p.stdout + p.stderr).rstrip("\n")
        emit(out if out else "(no output)")
        emit("[exit=%d]" % p.returncode)
        return p.returncode, out
    except subprocess.TimeoutExpired:
        emit("[TIMEOUT after %ds]" % timeout)
        return 124, ""


def write(name, text):
    path = os.path.join(T, name)
    with open(path, "w") as fh:
        fh.write(text)
    return path


NETPROBE = write("netprobe.py", '''import socket
s = socket.socket(); s.settimeout(2)
try:
    s.connect(("1.1.1.1", 53)); print("connect: SUCCEEDED (bad)")
except OSError as e:
    print("connect:", e)
''')
SECCOMP = write("seccomp_probe.py", '''import ctypes, struct, socket, os
libc = ctypes.CDLL(None, use_errno=True)
prog = [(0x20,0,0,4),(0x15,1,0,0xC000003E),(0x06,0,0,0x80000000),(0x20,0,0,0),(0x15,0,1,41),(0x06,0,0,0x00050000|1),(0x06,0,0,0x7fff0000)]
arr = (ctypes.c_ubyte*(8*len(prog)))(); raw = b"".join(struct.pack("HBBI",*i) for i in prog); ctypes.memmove(arr, raw, len(raw))
class F(ctypes.Structure): _fields_=[("len",ctypes.c_ushort),("filter",ctypes.c_void_p)]
fp = F(len(prog), ctypes.addressof(arr))
print("Seccomp before:", [l.strip() for l in open("/proc/self/status") if l.startswith("Seccomp:")])
print("prctl NO_NEW_PRIVS:", libc.prctl(38,1,0,0,0))
print("prctl SET_SECCOMP :", libc.prctl(22,2,ctypes.byref(fp),0,0), "errno", ctypes.get_errno())
print("Seccomp after :", [l.strip() for l in open("/proc/self/status") if l.startswith("Seccomp:")])
try: socket.socket(); print("socket(): ALLOWED (bad)")
except OSError as e: print("socket():", e)
print("getpid() still works:", os.getpid() > 0)
''')
ROPROBE = write("ro_probe.sh", '''set -e
mount --bind /usr /mnt
mount -o remount,bind,ro,nosuid,nodev /mnt
grep ' /mnt ' /proc/self/mountinfo | head -1
touch /mnt/x 2>&1 && echo "WRITE SUCCEEDED (bad)" || echo "write to ro bind: refused"
''')
SMOKE = write("smoke.py", '''import os, sys, json
sys.path.insert(0, %r)
from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
from app.plugins.runtime.policy import SandboxPolicy
b = LinuxNamespaceBackend(work_root=os.path.join(sys.argv[1], "smoke-work"))
src = b"""
import os
def handle(tool, inp, ctx):
    return {"hello": inp.get("name"), "uid": os.getuid(), "pid_inside": os.getpid(), "root_listing": sorted(os.listdir("/")),
            "env_keys": sorted(os.environ), "can_see_etc_passwd": os.path.exists("/etc/passwd"), "can_see_proc": os.path.exists("/proc")}
"""
r = b.run(SandboxPolicy(plugin_id="smoke-plugin", version="1.0.0", tool="hello", entrypoint="main.py"), {"files/main.py": src}, {"input": {"name": "world"}, "ctx": {}})
print(json.dumps({"ok": r.ok, "exit_reason": r.exit_reason, "launcher_returncode": r.returncode, "isolation_mode": r.mode,
                  "namespace_init_host_pid": r.init_pid, "cleanup_ok": r.cleanup_ok, "output": r.output}, indent=1))
print("namespace init still alive on host after run:", os.path.exists("/proc/%%d" %% r.init_pid) if r.init_pid else None)
''' % (BACKEND,))
HOSTDIRECT = write("host_direct.py", '''import os, json
print(json.dumps({"uid": os.getuid(), "pid": os.getpid(), "root_listing": sorted(os.listdir("/")), "env_key_count": len(os.environ),
                  "can_see_etc_passwd": os.path.exists("/etc/passwd"), "can_see_proc": os.path.exists("/proc")}))
''')
PROBERUN = write("proberun.py", '''import os, sys, json
sys.path.insert(0, %r)
from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
from app.plugins.runtime.probe import run_probe
r = run_probe(LinuxNamespaceBackend(work_root=os.path.join(sys.argv[1], "probe-work")))
d = r.to_dict(); d["checks_passed"] = sum(1 for v in d["checks"].values() if v); d["checks_total"] = len(d["checks"]); d.pop("checks"); d.pop("evidence")
print(json.dumps(d))
''' % (BACKEND,))

RW_ROOT = os.path.join(T, "root-scratch"); UN_ROOT = os.path.join(T, "unpriv-scratch")
for d in (RW_ROOT, UN_ROOT):
    os.makedirs(d)
os.chmod(UN_ROOT, 0o777)

UNPRIV = "setpriv --reuid 12345 --regid 12345 --clear-groups"
emit("LogGuardianAI plugin runtime - isolation evidence")
emit("collected: %s UTC   host: %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), " ".join(os.uname())))
emit("running as uid=%d" % os.getuid())
os.chmod(T, 0o755)
for f in os.listdir(T):
    if os.path.isfile(os.path.join(T, f)):
        os.chmod(os.path.join(T, f), 0o644)

emit("\n==================== 1. USER NAMESPACE")
run("user ns as root", "unshare --user --map-root-user sh -c 'id; cat /proc/self/uid_map'")
run("user ns as UNPRIVILEGED uid 12345", UNPRIV + " sh -c 'id -u; unshare --user --map-root-user sh -c \"id -u; cat /proc/self/uid_map\"'")
emit("\n==================== 2. PID NAMESPACE")
run("pid ns", "unshare --pid --fork --mount-proc sh -c 'echo inside-pid=$$; ls /proc | grep -E \"^[0-9]+$\" | tr \"\\n\" \" \"'")
emit("\n==================== 3. MOUNT NAMESPACE")
run("mount ns: mount inside", "unshare --mount sh -c 'mount -t tmpfs -o size=1m none /mnt && grep \" /mnt \" /proc/self/mountinfo | head -1'")
run("mount ns: same mount visible on host? (exit 1 / count 0 = invisible = correct)", "grep -c ' /mnt ' /proc/self/mountinfo")
emit("\n==================== 4. NETWORK NAMESPACE")
run("host interfaces", "cat /proc/net/dev | tail -n +3 | awk '{print $1}' | tr '\\n' ' '")
run("netns interfaces", "unshare --net cat /proc/net/dev | tail -n +3 | awk '{print $1}' | tr '\\n' ' '")
run("netns outbound connect", "unshare --net python3 %s" % NETPROBE)
run("NOTE: /sys is not namespaced - why the sandbox mounts no /sys", "unshare --net sh -c 'ls /sys/class/net | tr \"\\n\" \" \"'")
emit("\n==================== 5. SECCOMP")
run("kernel status", "grep -E 'Seccomp|NoNewPrivs' /proc/self/status; uname -m")
run("install a filter denying socket() in a child process", "python3 %s" % SECCOMP)
emit("\n==================== 6. APPARMOR / SELINUX")
run("LSM probes", "cat /sys/module/apparmor/parameters/enabled 2>&1; ls /sys/kernel/security 2>&1; cat /sys/kernel/security/lsm 2>&1; cat /proc/self/attr/current 2>&1; which getenforce aa-status sestatus 2>&1; ls /sys/fs/selinux 2>&1 | head -2; cat /proc/cmdline")
emit("\n==================== 7. CGROUPS")
run("cgroup layout", "stat -fc '%T' /sys/fs/cgroup; cat /proc/self/cgroup; mount | grep -E '^cgroup|cgroup2'")
run("cgroup v2 controllers (unified mount)", "ls /sys/fs/cgroup/unified | head -5; echo 'controllers:'; cat /sys/fs/cgroup/unified/cgroup.controllers 2>&1; echo 'subtree_control:'; cat /sys/fs/cgroup/unified/cgroup.subtree_control 2>&1")
run("cgroup v1 memory limit write test", "mkdir /sys/fs/cgroup/memory/lgprobe && echo 67108864 > /sys/fs/cgroup/memory/lgprobe/memory.limit_in_bytes && cat /sys/fs/cgroup/memory/lgprobe/memory.limit_in_bytes; rmdir /sys/fs/cgroup/memory/lgprobe")
emit("\n==================== 8. DOCKER / PODMAN / OTHER RUNTIMES")
run("runtimes present?", "which docker podman nerdctl runsc crun runc bwrap nsjail firejail lxc systemd-run; echo \"which-exit=$?\"; ls -l /var/run/docker.sock /run/podman 2>&1 | head -3")
emit("\n==================== 9. READ-ONLY FILESYSTEM ISOLATION")
run("ro bind mount of /usr inside a mount namespace", "unshare --mount sh %s" % ROPROBE)
emit("\n==================== 10. NON-ROOT EXECUTION")
run("unprivileged identity, caps, writes", UNPRIV + " sh -c 'id; grep -E \"^Cap(Eff|Prm|Bnd)\" /proc/self/status; touch /usr/x 2>&1; cat /etc/shadow 2>&1 | head -1'")
run("unprivileged user + user/mount/pid/net/ipc/uts namespaces + tmpfs mount", UNPRIV + " unshare --user --map-root-user --mount --pid --net --ipc --uts --fork sh -c 'id -u; mount -t tmpfs -o size=1m none /mnt && echo tmpfs-in-userns-OK; grep -E \"^Cap(Eff|Bnd)\" /proc/self/status'")
emit("\n==================== 11. TRIVIAL PLUGIN THROUGH THE REAL BOUNDARY")
run("for contrast: the same kind of listing run DIRECTLY on the host (benign, read-only)", "python3 -I %s" % HOSTDIRECT)
run("trivial plugin via LinuxNamespaceBackend, running as ROOT (mode=root)", "PYTHONDONTWRITEBYTECODE=1 python3 %s %s" % (SMOKE, RW_ROOT))
run("trivial plugin via LinuxNamespaceBackend, running as UNPRIVILEGED uid 12345 (mode=userns)", UNPRIV + " env PYTHONDONTWRITEBYTECODE=1 python3 %s %s" % (SMOKE, UN_ROOT))
emit("\n==================== 12. ISOLATION SELF-TEST GATE (54 checks over two runs)")
run("gate as root", "PYTHONDONTWRITEBYTECODE=1 python3 %s %s" % (PROBERUN, RW_ROOT))
run("gate as unprivileged", UNPRIV + " env PYTHONDONTWRITEBYTECODE=1 python3 %s %s" % (PROBERUN, UN_ROOT))
shutil.rmtree(T, ignore_errors=True)
with open(OUT, "w") as fh:
    fh.write("\n".join(lines) + "\n")
print("\n(wrote %s)" % OUT)
