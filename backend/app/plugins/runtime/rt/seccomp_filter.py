"""seccomp-BPF filter installed inside the sandbox before any plugin code is imported.

Pure stdlib (ctypes + struct). x86_64 only: on any other architecture ``install`` raises and the
runner refuses to run the plugin (fail closed). The filter is a *deny list layered on top of*
namespaces, dropped capabilities, no_new_privs, an empty network namespace and a read-only
root. It is defence in depth, not the only barrier.

Policy: syscalls that create processes (fork/vfork/clone without CLONE_THREAD), execute programs
(execve/execveat/memfd_create), open sockets, mount/chroot/pivot, trace other processes, load
kernel code, use io_uring/bpf/perf, change time, or use keyrings return EPERM. clone3 returns
ENOSYS so glibc falls back to the (argument-filterable) clone used for threads. A wrong
architecture or an x32 syscall number kills the process.
"""
import ctypes
import platform
import struct

AUDIT_ARCH_X86_64 = 0xC000003E
PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2
RET_ALLOW = 0x7FFF0000
RET_KILL_PROCESS = 0x80000000
RET_ERRNO = 0x00050000
EPERM, ENOSYS = 1, 38
CLONE_THREAD = 0x00010000

DENY_EPERM = {
    "ptrace": 101, "process_vm_readv": 310, "process_vm_writev": 311, "kcmp": 312,
    "mount": 165, "umount2": 166, "pivot_root": 155, "chroot": 161, "unshare": 272, "setns": 308,
    "open_tree": 428, "move_mount": 429, "fsopen": 430, "fsconfig": 431, "fsmount": 432, "fspick": 433,
    "mount_setattr": 442,
    "kexec_load": 246, "kexec_file_load": 320, "init_module": 175, "finit_module": 313, "delete_module": 176,
    "bpf": 321, "perf_event_open": 298, "userfaultfd": 323, "io_uring_setup": 425, "io_uring_enter": 426,
    "io_uring_register": 427, "keyctl": 250, "add_key": 248, "request_key": 249,
    "reboot": 169, "swapon": 167, "swapoff": 168, "settimeofday": 164, "clock_settime": 227,
    "clock_adjtime": 305, "adjtimex": 159, "acct": 163, "quotactl": 179, "iopl": 172, "ioperm": 173,
    "open_by_handle_at": 304, "name_to_handle_at": 303, "mknod": 133, "mknodat": 259,
    "syslog": 103, "lookup_dcookie": 212, "pidfd_getfd": 438, "process_madvise": 440,
    "socket": 41, "socketpair": 53, "connect": 42, "accept": 43, "accept4": 288, "bind": 49, "listen": 50,
    "execve": 59, "execveat": 322, "memfd_create": 319, "fork": 57, "vfork": 58,
}
SYS_CLONE, SYS_CLONE3 = 56, 435


class SockFilter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint)]


class SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(SockFilter))]


def build_program():
    """Return a list of (code, jt, jf, k) with all jump targets resolved."""
    LD, JEQ, JSET, JGE, JA, RET = 0x20, 0x15, 0x45, 0x35, 0x05, 0x06
    ins = []          # (code, jt_label, jf_label, k)  labels: None=fallthrough, str=named

    def add(code, jt=None, jf=None, k=0):
        ins.append([code, jt, jf, k])

    labels = {}

    def label(name):
        labels[name] = len(ins)

    add(LD, k=4)                                    # arch
    add(JEQ, "arch_ok", "kill", AUDIT_ARCH_X86_64)
    label("arch_ok")
    add(LD, k=0)                                    # syscall number
    add(JSET, "kill", None, 0x40000000)             # x32 ABI numbers
    for nr in sorted(set(DENY_EPERM.values())):
        add(JEQ, "eperm", None, nr)
    add(JEQ, "enosys", None, SYS_CLONE3)
    add(JEQ, "clone_chk", None, SYS_CLONE)
    add(JA, k=0)
    ins[-1][1] = "allow"                            # unconditional jump to allow
    label("clone_chk")
    add(LD, k=16)                                   # args[0] = clone flags (low 32 bits)
    add(JSET, "allow", "eperm", CLONE_THREAD)
    label("allow");  add(RET, k=RET_ALLOW)
    label("eperm");  add(RET, k=RET_ERRNO | EPERM)
    label("enosys"); add(RET, k=RET_ERRNO | ENOSYS)
    label("kill");   add(RET, k=RET_KILL_PROCESS)

    out = []
    for i, (code, jt, jf, k) in enumerate(ins):
        if code == JA:
            out.append((code, 0, 0, labels[jt] - (i + 1)))
            continue
        if code == RET or code == LD:
            out.append((code, 0, 0, k))
            continue
        jt_off = 0 if jt is None else labels[jt] - (i + 1)
        jf_off = 0 if jf is None else labels[jf] - (i + 1)
        if not (0 <= jt_off < 256 and 0 <= jf_off < 256):
            raise RuntimeError("seccomp jump out of range")
        out.append((code, jt_off, jf_off, k))
    return out


def install():
    """Install the filter on the calling process (irreversible). Raises on any failure."""
    if platform.machine() != "x86_64":
        raise RuntimeError("seccomp filter is implemented for x86_64 only")
    prog = build_program()
    arr = (SockFilter * len(prog))(*[SockFilter(*i) for i in prog])
    fprog = SockFprog(len(prog), ctypes.cast(arr, ctypes.POINTER(SockFilter)))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise RuntimeError("PR_SET_NO_NEW_PRIVS failed")
    if libc.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(fprog), 0, 0) != 0:
        raise RuntimeError("seccomp filter installation failed (errno %d)" % ctypes.get_errno())
