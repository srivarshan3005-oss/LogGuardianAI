"""Sandbox policy derived from a verified manifest + administrator grants.

The policy is the single source of truth for what a sandbox may do. It is computed
on the host from data the host has verified; nothing the plugin says can widen it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .errors import PolicyError

MIB = 1024 * 1024
# Ceilings the runtime will never exceed, whatever a manifest asks for.
MAX_CPU_SECONDS = 60
MAX_MEMORY_MB = 512
MAX_TIMEOUT_SECONDS = 60
MAX_OUTPUT_KB = 1024
MAX_WORKSPACE_MB = 32
DEFAULT_WORKSPACE_MB = 8
# CPython needs address space beyond the plugin's own data (interpreter, libs, thread stacks).
# RLIMIT_AS is a *virtual* limit, so the enforced cap is memory_mb + this overhead.
RUNTIME_AS_OVERHEAD_MB = 160
LOG_CAP_BYTES = 64 * 1024
LOG_FLOOD_KILL_BYTES = 8 * MIB
MAX_REQUEST_BYTES = 256 * 1024
MAX_RPC_BODY = 64 * 1024
MAX_RPC_RESPONSE = 256 * 1024
EGRESS_PORT = 443
MAX_EGRESS_CALLS = 16


@dataclass(frozen=True)
class SandboxPolicy:
    plugin_id: str
    version: str
    tool: str
    runtime: str = "python3.12"
    entrypoint: str = "main.py"
    cpu_seconds: int = 5
    memory_mb: int = 128
    timeout_seconds: int = 10
    output_kb: int = 64
    workspace_mb: int = 0                    # 0 => filesystem is entirely read-only
    egress_hosts: tuple = field(default_factory=tuple)   # exact hostnames; empty => no network at all
    max_egress_calls: int = MAX_EGRESS_CALLS

    @property
    def output_bytes(self) -> int:
        return self.output_kb * 1024

    @property
    def address_space_bytes(self) -> int:
        return (self.memory_mb + RUNTIME_AS_OVERHEAD_MB) * MIB

    def validate(self) -> None:
        for name, v, hi in (("cpu_seconds", self.cpu_seconds, MAX_CPU_SECONDS),
                            ("memory_mb", self.memory_mb, MAX_MEMORY_MB),
                            ("timeout_seconds", self.timeout_seconds, MAX_TIMEOUT_SECONDS),
                            ("output_kb", self.output_kb, MAX_OUTPUT_KB),
                            ("workspace_mb", self.workspace_mb, MAX_WORKSPACE_MB)):
            if not isinstance(v, int) or isinstance(v, bool) or v < (0 if name == "workspace_mb" else 1) or v > hi:
                raise PolicyError(f"{name} outside permitted range")
        if self.runtime != "python3.12":
            raise PolicyError(f"runtime {self.runtime!r} is not supported by this runtime (python3.12 only)")
        if self.egress_hosts and self.max_egress_calls < 1:
            raise PolicyError("egress enabled without a call budget")


def build_policy(manifest: dict, tool: dict, granted_permissions: set[str],
                 granted_hosts: set[str] | None = None) -> SandboxPolicy:
    """Derive the policy for one tool call.

    * Only manifests declaring ``execution.mode == "sandboxed"`` can run.
    * Every permission the tool needs must be both declared by the manifest and granted.
    * Network = declared hosts ∩ granted hosts, and only if ``network:egress`` is granted.
    * Workspace (writable tmpfs) only if ``filesystem:workspace`` is granted and the tool uses it.
    """
    ex = manifest.get("execution", {})
    if ex.get("mode") != "sandboxed":
        raise PolicyError("only plugins declaring execution.mode 'sandboxed' can execute")
    declared = {p["name"]: p for p in manifest.get("permissions", [])}
    needed = set(tool.get("permissions", []))
    if not needed <= set(declared):
        raise PolicyError("tool needs permissions the manifest does not declare")
    if not needed <= granted_permissions:
        missing = sorted(needed - granted_permissions)
        raise PolicyError(f"permissions not granted by an administrator: {missing}")
    hosts: tuple = ()
    if "network:egress" in needed:
        declared_hosts = set(declared["network:egress"].get("hosts", []))
        chosen = declared_hosts if granted_hosts is None else (declared_hosts & set(granted_hosts))
        hosts = tuple(sorted(chosen))
        if not hosts:
            raise PolicyError("network:egress granted but no declared hostname was approved")
    lim = ex["limits"]
    pol = SandboxPolicy(
        plugin_id=manifest["id"], version=manifest["version"], tool=tool["name"],
        runtime=ex["runtime"], entrypoint=manifest["entrypoint"],
        cpu_seconds=lim["cpu_seconds"], memory_mb=lim["memory_mb"],
        timeout_seconds=lim["timeout_seconds"], output_kb=min(lim["output_kb"], MAX_OUTPUT_KB),
        workspace_mb=DEFAULT_WORKSPACE_MB if "filesystem:workspace" in needed else 0,
        egress_hosts=hosts)
    pol.validate()
    return pol
