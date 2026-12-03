"""Linux isolation launcher (stdlib only). Executed on the host as ``python -I -S -B launcher.py <json>``.

Stage 1 (host namespaces): unshare mount/pid/net/ipc/uts (+ user namespace when not root), fork.
Stage 2 (pid 1 of the new pid namespace, a tiny supervisor): build a private root on tmpfs, bind the
  interpreter's /usr read-only, the runner (/rt) and plugin payload (/plugin) read-only, an optional
  size-limited writable /work tmpfs, minimal /dev; pivot_root, detach the host root, remount / read-only.
Stage 3 (plugin process): rlimits, drop bounding set and all capabilities, switch to an unprivileged uid
  (root mode), no_new_privs, non-dumpable, close stray fds, exec the runner with an empty environment.

There is deliberately no /proc, /sys or /etc inside the sandbox and no network interface.
Any setup error aborts before plugin code runs (status event "error").
"""
import ctypes
import json
import os
import resource
import signal
import socket
import sys

MS_RDONLY, MS_NOSUID, MS_NODEV, MS_NOEXEC = 1, 2, 4, 8
MS_REMOUNT, MS_NOATIME, MS_NODIRATIME, MS_BIND = 32, 1024, 2048, 4096
MS_REC, MS_PRIVATE, MS_RELATIME = 16384, 1 << 18, 1 << 21
CLONE_NEWNS, CLONE_NEWUSER, CLONE_NEWPID = 0x00020000, 0x10000000, 0x20000000
CLONE_NEWNET, CLONE_NEWIPC, CLONE_NEWUTS = 0x40000000, 0x08000000, 0x04000000
PR_SET_PDEATHSIG, PR_SET_DUMPABLE, PR_CAPBSET_READ, PR_CAPBSET_DROP, PR_SET_NO_NEW_PRIVS, PR_CAP_AMBIENT = 1, 4, 23, 24, 38, 47
SYS_PIVOT_ROOT = 155      # x86_64

libc = ctypes.CDLL(None, use_errno=True)
libc.mount.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_ulong, ctypes.c_char_p]
STATUS_FD = None


def status(**kw):
    if STATUS_FD is not None:
        try:
            os.write(STATUS_FD, (json.dumps(kw) + "\n").encode())
        except OSError:
            pass


def check(rc, what):
    if rc != 0:
        raise OSError(ctypes.get_errno(), "%s failed: %s" % (what, os.strerror(ctypes.get_errno())))


def b(x):
    return x.encode() if isinstance(x, str) else x


def mount(src, tgt, fstype, flags, data=None):
    check(libc.mount(b(src) if src else None, b(tgt), b(fstype) if fstype else None, flags, b(data) if data else None),
          "mount(%s)" % tgt)


def _inherited_flags(path):
    f = os.statvfs(path).f_flag
    out = 0
    if f & 1: out |= MS_RDONLY
    if f & 2: out |= MS_NOSUID
    if f & 4: out |= MS_NODEV
    if f & 8: out |= MS_NOEXEC
    if f & 1024: out |= MS_NOATIME
    elif f & 4096: out |= MS_RELATIME
    if f & 2048: out |= MS_NODIRATIME
    return out


def bind(src, dst, ro=True, extra=0, rec=False):
    if os.path.isdir(src):
        os.makedirs(dst, exist_ok=True)
    else:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.close(os.open(dst, os.O_CREAT | os.O_WRONLY, 0o600))
    mount(src, dst, None, MS_BIND | (MS_REC if rec else 0))
    flags = _inherited_flags(dst) | extra | (MS_RDONLY if ro else 0)
    mount(None, dst, None, MS_BIND | MS_REMOUNT | flags)


def drop_all_caps():
    for cap in range(64):
        present = libc.prctl(PR_CAPBSET_READ, cap, 0, 0, 0)
        if present < 0:                      # EINVAL: past the last capability this kernel knows
            break
        if present == 1 and libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "capbset_drop cap %d" % cap)

    class Hdr(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]

    class Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]
    hdr = Hdr(0x20080522, 0)
    data = (Data * 2)()
    check(libc.capset(ctypes.byref(hdr), ctypes.byref(data)), "capset")
    libc.prctl(PR_CAP_AMBIENT, 4, 0, 0, 0)       # clear ambient (ignore if unsupported)


def build_root(cfg):
    root = cfg["newroot"]
    mount("none", "/", None, MS_REC | MS_PRIVATE)
    mount("tmpfs", root, "tmpfs", MS_NOSUID | MS_NODEV, "size=2m,nr_inodes=512,mode=0755")
    for d in cfg["system_dirs"]:                         # e.g. /usr (bind) and /lib,/bin symlinks
        src = "/" + d
        if os.path.islink(src):
            os.symlink(os.readlink(src), os.path.join(root, d))
        elif os.path.isdir(src):
            bind(src, os.path.join(root, d), ro=True, rec=True)
    bind(cfg["rt_dir"], root + "/rt", ro=True, extra=MS_NOSUID | MS_NODEV | MS_NOEXEC)
    bind(cfg["payload_dir"], root + "/plugin", ro=True, extra=MS_NOSUID | MS_NODEV | MS_NOEXEC)
    os.makedirs(root + "/dev", exist_ok=True)
    mount("tmpfs", root + "/dev", "tmpfs", MS_NOSUID | MS_NOEXEC, "size=64k,nr_inodes=16,mode=0755")
    for node in ("null", "zero", "urandom", "random"):
        bind("/dev/" + node, root + "/dev/" + node, ro=False, extra=MS_NOSUID | MS_NOEXEC)
    # the /dev tmpfs itself must be read-only (in user-namespace mode the plugin is uid 0 and would own it)
    mount(None, root + "/dev", None, MS_BIND | MS_REMOUNT | _inherited_flags(root + "/dev") | MS_RDONLY)
    os.makedirs(root + "/work", exist_ok=True)
    if cfg["workspace_bytes"] > 0:
        mount("tmpfs", root + "/work", "tmpfs", MS_NOSUID | MS_NODEV | MS_NOEXEC,
              "size=%d,nr_inodes=256,mode=1777" % cfg["workspace_bytes"])
    os.chdir(root)
    check(libc.syscall(SYS_PIVOT_ROOT, b"."  , b"."), "pivot_root")
    check(libc.umount2(b".", 2), "umount old root")      # MNT_DETACH: host root is gone from this namespace
    os.chdir("/")
    mount(None, "/", None, MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV)
    try:
        socket.sethostname("sandbox")
    except OSError:
        pass


def plugin_process(cfg, userns):
    resource.setrlimit(resource.RLIMIT_CPU, (cfg["cpu_seconds"], cfg["cpu_seconds"] + 1))
    resource.setrlimit(resource.RLIMIT_AS, (cfg["as_bytes"], cfg["as_bytes"]))
    resource.setrlimit(resource.RLIMIT_FSIZE, (cfg["fsize_bytes"], cfg["fsize_bytes"]))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_MEMLOCK, (0, 0))
    resource.setrlimit(resource.RLIMIT_STACK, (8 * 1024 * 1024, 8 * 1024 * 1024))
    if not userns:       # unique uid per sandbox => RLIMIT_NPROC bounds only this sandbox's threads
        resource.setrlimit(resource.RLIMIT_NPROC, (cfg["nproc"], cfg["nproc"]))
    if STATUS_FD is None:       # fail closed: the status pipe must exist before any hardening step runs
        raise RuntimeError("sandbox status fd was not initialised")
    sfd = STATUS_FD
    os.closerange(3, sfd)
    os.closerange(sfd + 1, 4096)
    for cap in range(64):
        libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0)
    if not userns:
        os.setgroups([])
        os.setresgid(cfg["gid"], cfg["gid"], cfg["gid"])
        os.setresuid(cfg["uid"], cfg["uid"], cfg["uid"])
    drop_all_caps()
    check(libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "no_new_privs")
    libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    os.chdir("/work" if cfg["workspace_bytes"] > 0 else "/")
    env = {"PATH": "/usr/bin", "HOME": "/work", "TMPDIR": "/work", "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONHASHSEED": "random", "LANG": "C.UTF-8"}
    status(event="exec")
    os.execve(cfg["python"], [cfg["python"], "-I", "-S", "-B", "/rt/runner.py"], env)


def supervisor(cfg, userns):
    libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
    build_root(cfg)
    pid = os.fork()
    if pid == 0:
        try:
            plugin_process(cfg, userns)
        except BaseException as exc:
            status(event="error", stage="plugin_setup", msg=str(exc)[:200])
        os._exit(72)
    drop_all_caps()                      # the supervisor never needs privileges after setup
    libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
    _, st = os.waitpid(pid, 0)
    os._exit(os.WEXITSTATUS(st) if os.WIFEXITED(st) else 128 + os.WTERMSIG(st))


def main():
    global STATUS_FD
    cfg = json.loads(sys.argv[1])
    STATUS_FD = cfg["status_fd"]
    os.set_inheritable(STATUS_FD, False)
    userns = os.geteuid() != 0
    try:
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
        euid, egid = os.geteuid(), os.getegid()
        flags = CLONE_NEWNS | CLONE_NEWPID | CLONE_NEWNET | CLONE_NEWIPC | CLONE_NEWUTS | (CLONE_NEWUSER if userns else 0)
        os.unshare(flags)
        if userns:
            with open("/proc/self/setgroups", "w") as f: f.write("deny")
            with open("/proc/self/uid_map", "w") as f: f.write("0 %d 1" % euid)
            with open("/proc/self/gid_map", "w") as f: f.write("0 %d 1" % egid)
        pid = os.fork()
    except BaseException as exc:
        status(event="error", stage="namespaces", msg=str(exc)[:200])
        os._exit(71)
    if pid == 0:
        try:
            supervisor(cfg, userns)
        except BaseException as exc:
            status(event="error", stage="root_setup", msg=str(exc)[:200])
            os._exit(73)
    status(event="init_pid", pid=pid, mode="userns" if userns else "root")
    _, st = os.waitpid(pid, 0)
    os._exit(os.WEXITSTATUS(st) if os.WIFEXITED(st) else 128 + os.WTERMSIG(st))


main()
