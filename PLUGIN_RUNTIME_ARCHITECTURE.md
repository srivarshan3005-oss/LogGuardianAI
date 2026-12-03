# Plugin Runtime Architecture (Step 2)

Executable plugins are **signed `.lgpkg` packages** (Step 1) that run in a **Linux-namespace sandbox** that this
repository builds and tests itself. Nothing is ever executed on the host: if the isolation boundary cannot be
verified on the current machine, execution is **BLOCKED** (HTTP 503) - there is no fallback to a weaker mode.

> Evidence: `PLUGIN_RUNTIME_ISOLATION_EVIDENCE.txt` (raw probe output with commands and exit codes) and
> `PLUGIN_RUNTIME_TEST_REPORT.md`. This is a namespace + seccomp sandbox on a *shared kernel*. It is not a virtual machine
> and is not claimed to be equivalent to gVisor/Firecracker-style isolation.

## 1. What runs where

```
 API (/api/v1/plugin-runtime)  -> PluginRuntimeService (host)  -> LinuxNamespaceBackend (host) -> launcher.py -> runner.py (sandbox)
   auth, org, admin check         verify -> gate -> approvals       spawn, frames, limits, kill        namespaces,        seccomp, then
                                  -> policy -> run -> audit         egress broker (host)               mounts, caps       plugin code
```

## 2. Execution pipeline (every call, nothing skipped)

1. Caller authorisation (organisation scoped; humans-only for lifecycle and approvals).
2. Stored package blob re-checked against its SHA-256.
3. **Full Step 1 verification re-run with a freshly loaded revocation list**: archive safety, integrity, manifest v2,
   Ed25519 signature, publisher/key trust, revocation. A revoked package is refused *and auto-disabled*; if the revocation
   source is unavailable, execution is refused (fail closed).
4. **Isolation gate**: the built-in self-test must have passed on this host.
5. Tool lookup and input validation against the manifest schema (unknown fields rejected).
6. Administrator grants (declared ∩ granted) and, for `requires_approval` tools, a **single-use, input-bound, expiring approval
   from a human administrator** (agents cannot approve; approvals do not survive an update to another version).
7. Sandbox policy -> execution inside the boundary -> output validated against the manifest schema and labelled
   `untrusted-plugin-output`.
8. Execution record (bounded logs), hash-chained audit event, cleanup.

## 3. The isolation boundary - what is enforced

| Control | Mechanism | Status |
|---|---|---|
| Filesystem view | New **mount namespace**, tmpfs root, `pivot_root`, host root detached. Only `/usr` (+`/lib*`,`/bin`,`/sbin` links), the runner (`/rt`), the plugin payload (`/plugin`), minimal `/dev` nodes and `/work` exist. **No `/etc`, `/proc`, `/sys`, `/home`, `/tmp`.** | enforced + tested |
| Read-only by default | Root tmpfs, `/usr`, `/rt`, `/plugin`, `/dev` are read-only mounts (`EROFS` is required by the gate, not just `EACCES`); payload and runner are `noexec` (native libraries cannot be mapped). `/work` is writable only if `filesystem:workspace` is granted. | enforced + tested |
| Storage limit | `/work` is a `tmpfs` with a byte quota and inode cap; `RLIMIT_FSIZE`. | enforced + tested (disk-fill, inode-fill) |
| Process isolation | New **PID namespace** (plugin is pid 2; a capability-less supervisor is pid 1). Killing the launcher kills the namespace (`PDEATHSIG`). | enforced + tested |
| No network | New **network namespace** (loopback only) **and** `socket()`/`connect()`/`bind()` denied by seccomp. | enforced + tested |
| Hostname allow-list | Host-side **egress broker**: exact-hostname match, https/443 only, vetted public IPs only (rebinding-safe: one resolution, connection pinned to the vetted IP), no redirects, size and call budgets. | enforced + tested (incl. a real local TLS round trip); real-internet reachability BLOCKED here |
| No host secrets | The sandbox gets a hand-built 6-variable environment; stdin/stdout are the only inherited descriptors; no private key or app config path exists in the mount namespace. | enforced + tested |
| Privilege | All capabilities and the bounding set dropped, `no_new_privs`, non-dumpable. Root mode: unique unprivileged uid per concurrent sandbox. Unprivileged mode: user namespace (uid 0 inside, zero capabilities). | enforced + tested |
| System-call surface | **seccomp-BPF deny-list** installed *before* plugin code is imported (and the plugin is refused if installation fails): fork/vfork/clone-without-`CLONE_THREAD`, `execve*`, `memfd_create`, sockets, `mount`/`chroot`/`pivot_root`/`unshare`/`setns`, `ptrace`, `bpf`, `perf`, `io_uring`, keyrings, kernel modules, clock changes. Wrong architecture and x32 syscalls kill the process. x86_64 only. | enforced + tested |
| CPU | `RLIMIT_CPU` (cpu_seconds) + wall-clock timeout. | enforced + tested |
| Memory | `RLIMIT_AS` = `memory_mb` + 160 MiB interpreter overhead (**virtual** address space; no cgroup memory limit is used). | enforced + tested (bomb, incremental growth) |
| Other resources | `RLIMIT_NOFILE=64`, `RLIMIT_CORE=0`, `RLIMIT_NPROC=32` (root mode), log cap 64 KiB (+kill at 8 MiB), output cap per manifest, frame caps. | enforced + tested |
| Termination & cleanup | `SIGKILL` of the whole process group; namespace init verified gone; scratch directory removed; uid slot released. | enforced + tested |

## 4. Not enforced / unavailable (stated plainly)

* **cgroups**: this host exposes v1 (`memory`, `pids`, `cpu` writable) and a v2 mount **with no usable controllers**. cgroup limits are
  **NOT IMPLEMENTED**; the runtime does not rely on them (so resident-memory accounting of tmpfs is only bounded by tmpfs size).
* **AppArmor / SELinux**: not present on this host; no MAC profile is applied (**NOT IMPLEMENTED**).
* **Docker/Podman backend**: **NOT IMPLEMENTED** (no container runtime available to build and test against). Windows 11 hosts must
  use WSL2 (untested here, **BLOCKED**).
* **Kernel boundary**: namespaces + seccomp share the host kernel; a kernel vulnerability in an allowed syscall is out of scope.
  seccomp is a deny-list, not an allow-list.
* `/usr` of the host is visible read-only (needed for the Python interpreter): package/version information can be read.
* Python 3.12 pure-Python plugins only: no native extensions, no other runtimes (manifest `node22` is rejected by policy).
* Secret configuration values are not supported (no encrypted secret store): configs containing secret fields are refused.
* Runtime metadata lives in a local SQLite store (single node), not PostgreSQL; no Alembic migration was added or changed.
* Frontend lifecycle/approval UI: **IMPLEMENTED in Step 3** (React `/marketplace`; see `MARKETPLACE_GUIDE.md`). The UI includes tool-call approval decisions (Security & audit), but has no screen to execute plugin tools (**NOT IMPLEMENTED**; the API exists).
* Agent-workflow tool registration: **NOT IMPLEMENTED**; the service already distinguishes `kind="agent"` and enforces that agents
  cannot administer or self-approve.

## 5. The isolation gate

`probe.run_probe` runs a probe plugin through the **real** backend (twice: without and with a workspace) and evaluates **27 checks per
run (54 total)** such as: minimal filesystem view, no host directories, canary host file unreadable, scrubbed environment, `EROFS` on every
read-only path, workspace matches policy, no INET/UNIX sockets, no `fork`/`execve`/`memfd`, capabilities zero, `mount`/`unshare`/`chroot`/
`ptrace`/`bpf` denied, seccomp active (`prctl(PR_GET_SECCOMP)==2`), `no_new_privs`, pid namespace, rlimits applied, cleanup complete, and
"not over-restricted" (threads and `/dev/urandom` still work). Every check is chosen so that it would visibly fail if its layer were removed.
`LG_REQUIRE_SANDBOX_TESTS=1` turns an unverified boundary into a test *failure* instead of a skip.
Negative-control tests sabotage a private copy of the launcher/runner (no seccomp, host `/etc` leaked, no `pivot_root`, no capability drop,
no uid switch, read-only flags removed, env leak, rlimit removed) and require the gate to fail.

## 6. Lifecycle

`install` (admin, full verification, grants must be declared, config validated, **disabled** by default) -> `enable` (admin, isolation gate +
re-verification) -> `execute` -> `disable` / `update` (higher version, same publisher; lands **disabled**; added permissions recorded in audit) ->
`rollback` (previous version, re-verified against the *current* revocation list) -> `uninstall` (removes rows, logs and unreferenced blobs;
audit retained). The audit log is hash-chained per organisation; `verify_audit_chain` detects edits and deletions.

## 7. Configuration (off by default)

See `config.py` and `.env.example`: `LG_PLUGIN_RUNTIME_ENABLED=true`, `LG_PLUGIN_TRUST_STORE`, `LG_PLUGIN_REVOCATIONS`
(+ optional `LG_PLUGIN_DATA_DIR`, `LG_PLUGIN_REVOCATION_STATE`, `LG_PLUGIN_WORK_ROOT`, `LG_PLUGIN_PLATFORM_VERSION`).
Unconfigured -> every endpoint returns 503.

## 8. Host requirements and expected behaviour

* Linux x86_64, Python 3.12+ with the *base* interpreter under `/usr`, kernel namespaces enabled.
* **Root mode** (service runs as root or with `CAP_SYS_ADMIN`): strongest (unique uid per sandbox, `RLIMIT_NPROC`).
* **Unprivileged mode**: needs unprivileged user namespaces. Some distributions restrict these (for example Ubuntu 24.04's AppArmor
  restriction); then the gate fails and execution is BLOCKED - the correct, fail-closed outcome. (Not exercised on such a distribution here.)
* Windows 11: run the backend inside WSL2 (not tested here). Docker Desktop is not used.
