# Plugin Runtime (Step 2) - Test Report

Environment: Linux 6.18.44 (Firecracker VM), x86_64, Python 3.12.3, 1 vCPU, root. No network, no PostgreSQL/Docker/pytest/FastAPI/Node.
Raw probe outputs with commands and exit codes: **`PLUGIN_RUNTIME_ISOLATION_EVIDENCE.txt`** (collected by `backend/scripts/collect_isolation_evidence.py`).
Statuses: PASS / FAIL / BLOCKED / NOT IMPLEMENTED. "PASS" for isolation is limited to *this host* and *this kernel*.

## 1. Host capability matrix

| Capability | Command (abridged; full text in evidence file) | Actual result | Status | Security implication |
|---|---|---|---|---|
| User namespace (root) | `unshare --user --map-root-user sh -c 'id; cat /proc/self/uid_map'` | `uid=0`, map `0 0 1`, exit 0 | PASS | - |
| User namespace (unprivileged) | `setpriv --reuid 12345 ... unshare --user --map-root-user ...` | uid 12345 -> 0 inside, map `0 12345 1`, exit 0 | PASS | Enables non-root deployment; may be disabled on hardened distros -> gate fails -> BLOCKED |
| PID namespace | `unshare --pid --fork --mount-proc sh -c 'echo $$; ls /proc'` | `inside-pid=1`, only pids `1 2 3 4` visible | PASS | Plugin cannot see/signal host processes; killing init kills the namespace |
| Mount namespace | `unshare --mount sh -c 'mount -t tmpfs ... /mnt; grep /mnt mountinfo'`, then `grep -c ' /mnt ' /proc/self/mountinfo` on host | mounted inside; host count `0` (exit 1 = invisible) | PASS | Private mounts never leak to the host |
| Network namespace | `unshare --net cat /proc/net/dev`; `unshare --net python3 netprobe.py` | only `lo:` (host: `lo ifb0 ifb1 eth0`); connect -> `[Errno 101] Network is unreachable` | PASS | No network stack by default. Note: `/sys` is *not* namespaced (still lists `eth0`), so the sandbox mounts no `/sys` |
| seccomp | child installs BPF denying `socket()` | `Seccomp: 0` -> `2`; `socket()` -> `EPERM`; `getpid()` works | PASS | Syscall filtering works; used as defence in depth |
| AppArmor / SELinux | `cat /sys/module/apparmor/parameters/enabled`, `/sys/kernel/security/lsm`, `/sys/fs/selinux`, `which getenforce aa-status` | files absent / `Invalid argument` | BLOCKED (unavailable); profile NOT IMPLEMENTED | No MAC layer; isolation relies on namespaces, seccomp, caps, rlimits |
| cgroups v2 | `cat /sys/fs/cgroup/unified/cgroup.controllers` | `hugetlb` only; hybrid layout (v1 `memory`, `pids`, `cpu`... + v2 unified) | FAIL (no usable v2 controllers) | No v2 memory/pids/cpu limits available |
| cgroups v1 | mkdir + write `memory.limit_in_bytes` | `67108864` accepted | PASS (primitive works) / NOT IMPLEMENTED (not integrated) | RSS-based accounting not used; memory bounded by `RLIMIT_AS` and tmpfs quotas |
| Docker / Podman | `which docker podman nerdctl runsc crun runc bwrap nsjail firejail lxc` | none (only `systemd-run`); no sockets | BLOCKED; backend NOT IMPLEMENTED | Cannot offer a container backend or Windows-via-Docker route |
| Read-only filesystem | `unshare --mount sh ro_probe.sh` (bind `/usr`, remount `ro`, `touch`) | `ro,nosuid,nodev` mount; `touch` -> `Read-only file system` | PASS | `EROFS` (not just permissions) is enforced and required by the gate |
| Non-root execution | `setpriv --reuid 12345 ... id; grep Cap /proc/self/status` | `CapPrm/CapEff = 0`; writes to `/usr`, reads of `/etc/shadow` denied; userns + tmpfs mount works | PASS | Two modes supported: root mode and unprivileged user-namespace mode |

## 2. Trivial plugin through the real boundary (evidence section 11)

`PYTHONDONTWRITEBYTECODE=1 python3 smoke.py <scratch>` runs a 5-line plugin through `LinuxNamespaceBackend` (exit 0). Result in **both** modes:
`ok=true`, `exit_reason=completed`, `pid_inside=2` (host sees namespace-init pid 1323/1327), `root_listing=[bin,dev,lib,lib64,plugin,rt,sbin,usr,work]`
(the same listing run directly on the host shows 25 entries including `etc`, `home`, `root`, `proc`), `env_keys` = 6 scrubbed variables (host: 31),
`can_see_etc_passwd=false`, `can_see_proc=false`, `uid=3000000` (root mode, unprivileged) / `0` with zero capabilities (userns mode),
namespace init gone after the run, scratch directory removed. **Execution occurred inside the intended isolation boundary: yes**, verified by
the plugin's own observations and by the 54-check gate (below), not by assumption.

## 3. Test results

| Item | Status | Exact command (from `backend/`) | Result |
|---|---|---|---|
| Python compilation | PASS | `python -m compileall -q app tests scripts` | exit 0 |
| **Step 1 re-run** (manifest v2 54, archive/integrity 40, signing/package 51, revocation/trust/CLI 43) | PASS | `python scripts/verify_plugin_runtime.py` (step1) | **188 tests, 0 failed** |
| Runtime core: policy, protocol, schema, egress incl. real TLS | PASS | `python -m unittest tests.test_runtime_core` | 32 tests |
| Runtime live adversarial sandbox suite (root mode) | PASS | `LG_REQUIRE_SANDBOX_TESTS=1 python -m unittest tests.test_runtime_sandbox` | 57 tests, 0 skipped |
| Same suite, unprivileged user-namespace mode | PASS | run as uid 12345 via `setpriv` | 57 tests, 1 skipped (root-mode-only negative control) |
| Lifecycle / approvals / org isolation / audit service | PASS | `python -m unittest tests.test_runtime_service` | 47 tests |
| Router logic (stubbed FastAPI; not HTTP-level) | PASS | `python -m unittest tests.test_runtime_router_glue` | 12 tests |
| Combined runtime run | PASS | verify script | 148 tests root, 148 unprivileged, 0 failed (5+ consecutive stable runs) |
| Isolation gate | PASS | `python scripts/collect_isolation_evidence.py` | 54/54 checks, both modes |
| Mutation check of security controls | PASS | `python scripts/mutation_check_runtime.py` | 18/18 caught |
| HTTP-level API tests (FastAPI/OpenAPI) | BLOCKED | - | FastAPI/pydantic/sqlalchemy not installed |
| Existing backend pytest suite / PostgreSQL migrations | BLOCKED | - | no pytest/PostgreSQL |
| Frontend tests/build/lint | BLOCKED | - | no node_modules/network |
| Dependency vulnerability scan | BLOCKED | - | no network |
| Docker/Podman backend | NOT IMPLEMENTED | - | no runtime available |
| Windows 11 native / WSL2 | BLOCKED | - | not testable here |
| Real-internet egress | BLOCKED | - | no network (broker logic and TLS path tested locally) |

## 4. Adversarial coverage (all executed inside the sandbox)

Host file reads and `..` traversal; host environment secrets and private key files; network (TCP/UDP/raw/unix sockets, DNS, urllib, host listener never contacted);
brokered egress (approved / unapproved / private IP / IP literal / rebinding / budget); subprocess, fork, exec, `posix_spawn`, raw `fork`/`vfork`/`clone`/`execve`/`execveat`,
`memfd_create`; fork bomb; `setuid(0)`, `mount`, `unshare`, `setns`, `chroot`, `pivot_root`, `ptrace`, `bpf`, `perf`, `io_uring`, keyctl, `init_module`, `reboot`, `mknod`, `/dev/mem`,
`kill(1)`; x32 ABI syscall; native-library mapping from the payload; writes to `/rt`, `/plugin`, `/usr`; memory bomb and incremental growth; CPU spin; sleeping and
signal-ignoring plugins; background threads; thread bomb; disk-fill and inode-fill; fd exhaustion; log and stdout flood; oversize output; crashes (SIGSEGV, `os._exit`, recursion);
import-time and syntax errors; forged/garbage/oversized/unknown protocol frames; state persistence between runs; cross-plugin payload visibility; 8-way concurrent execution with
distinct uids; failure of one sandbox not affecting others; uid-slot release and exhaustion; revoked / tampered / unsigned / untrusted-publisher packages at install, enable and execute.

## 5. Findings during Step 2 (all fixed; see `AUDIT_AND_REPAIR_REPORT.md` PSR-1..8)

Writable `/dev` in user-namespace mode (caught by the gate), weak gate checks (caught by negative controls), capability-drop ordering bug, test-suite skip masking, shared-scratch
test pollution, router error-handling gap, stale "no runtime" claims.

## 6. Verdict

Plugin execution is **enabled only where the gate passes** (this host: PASS in both modes). It stays **BLOCKED** on any host where it fails or cannot run. The sandbox shares the host
kernel; see `PLUGIN_RUNTIME_ARCHITECTURE.md` section 4 for the controls that are not enforced.
