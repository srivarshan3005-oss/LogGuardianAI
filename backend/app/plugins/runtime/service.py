"""Plugin runtime service: lifecycle (install / enable / disable / update / rollback / uninstall),
approvals and sandboxed execution.

Execution order for every call (each step fails closed, nothing is skipped or "softened"):

  1. caller authorisation (org-scoped; admin for lifecycle; humans only for approvals)
  2. package blob integrity vs recorded SHA-256
  3. FULL Step-1 verification, re-run at execution time with a *fresh* revocation list:
     archive safety -> integrity -> manifest v2 -> Ed25519 signature -> publisher/key trust -> revocation
  4. isolation gate: the sandbox self-test must have passed on this host (else BLOCKED, never "run anyway")
  5. tool lookup + input validation against the manifest schema
  6. administrator-granted permissions (declared ∩ granted) and required human approval (single use, input-bound)
  7. sandbox policy (CPU / memory / time / storage / hostnames) -> execution inside the isolation boundary
  8. output validation against the manifest schema; output is marked untrusted
  9. execution record + audit event + cleanup
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from ..archive import read_archive
from ..canonical import canonical_json
from ..errors import PluginSecurityError, RevokedError
from ..manifest_v2 import _version_tuple, parse_manifest_bytes, validate_schema_subset
from ..package import VerificationResult, verify_package
from ..revocation import RevocationList
from ..trust import TrustStore
from .egress import EgressBroker
from .errors import (ExecutionFailed, IsolationUnavailable, PolicyError, ProtocolError, ServiceError)
from .policy import build_policy
from .probe import RuntimeGate
from .protocol import validate_against_schema
from .store import LocalRuntimeStore

MAX_PACKAGE_BYTES = 10 * 1024 * 1024
APPROVAL_TTL_SECONDS = 600
MAX_LOG_CHARS = 16 * 1024


@dataclass(frozen=True)
class Actor:
    org_id: str
    user_id: str
    role: str = "member"            # "admin" | "member"
    kind: str = "user"              # "user" (human) | "agent" | "system"

    @property
    def label(self) -> str:
        return "%s:%s" % (self.kind, self.user_id)


class PluginRuntimeService:
    def __init__(self, store: LocalRuntimeStore, trust: TrustStore, revocation_provider: Callable[[], RevocationList],
                 gate: RuntimeGate, *, clock: Callable[[], float] = time.time, platform_version: str | None = None,
                 egress_factory: Callable | None = None, max_concurrent: int = 4, max_per_org: int = 2):
        self.store, self.trust, self.revocations, self.gate = store, trust, revocation_provider, gate
        self.clock, self.platform_version = clock, platform_version
        self.egress_factory = egress_factory or (lambda hosts: EgressBroker(hosts))
        self._sem = threading.BoundedSemaphore(max_concurrent)
        self._org_lock = threading.Lock()
        self._org_running: dict[str, int] = {}
        self.max_per_org = max_per_org

    # ------------------------------------------------------------------ helpers
    def _audit(self, actor: Actor, action: str, plugin_id: str = "", **detail) -> None:
        self.store.append_audit(actor.org_id, self.clock(), actor.user_id, actor.kind, action, plugin_id, detail)

    @staticmethod
    def _need_admin(actor: Actor) -> None:
        if actor.role != "admin" or actor.kind not in ("user", "system"):
            raise ServiceError("administrator privileges (human) required", 403)

    def _verify(self, package: bytes) -> tuple[VerificationResult, dict, dict]:
        """Full Step-1 chain with a fresh revocation list. Returns (result, manifest, entries)."""
        rl = self.revocations()                              # raises => fail closed
        res = verify_package(package, self.trust, rl, platform_version=self.platform_version)
        entries = read_archive(package)
        return res, parse_manifest_bytes(entries["manifest.json"]), entries

    def _verify_or_reject(self, actor: Actor, package: bytes, action: str, plugin_id: str = ""):
        if not isinstance(package, (bytes, bytearray)) or len(package) > MAX_PACKAGE_BYTES:
            self._audit(actor, action + "_rejected", plugin_id, reason="package_size")
            raise ServiceError("package missing or too large", 413)
        try:
            return self._verify(bytes(package))
        except PluginSecurityError as exc:
            self._audit(actor, action + "_rejected", plugin_id, reason=exc.code)
            raise ServiceError("package rejected: %s (%s)" % (exc.code, str(exc)[:200]), 422 if exc.code != "revoked" else 403) from None
        except Exception as exc:                              # e.g. revocation provider failure => fail closed
            self._audit(actor, action + "_rejected", plugin_id, reason="verification_unavailable")
            raise ServiceError("verification unavailable: %s" % type(exc).__name__, 503) from None

    @staticmethod
    def _validate_grants(manifest: dict, permissions, hosts) -> dict:
        declared = {p["name"]: p for p in manifest.get("permissions", [])}
        perms = sorted(set(permissions or []))
        if not set(perms) <= set(declared):
            raise ServiceError("cannot grant permissions the manifest does not declare", 422)
        out = {"permissions": perms, "hosts": []}
        if "network:egress" in perms:
            dh = set(declared["network:egress"]["hosts"])
            chosen = dh if hosts is None else set(hosts)
            if not chosen or not chosen <= dh:
                raise ServiceError("granted hostnames must be a non-empty subset of the declared hostnames", 422)
            out["hosts"] = sorted(chosen)
        elif hosts:
            raise ServiceError("hostnames can only be granted together with network:egress", 422)
        return out

    @staticmethod
    def _validate_config(manifest: dict, config: dict) -> dict:
        config = config or {}
        schema = manifest.get("config_schema")
        if schema is None:
            if config:
                raise ServiceError("plugin declares no configuration", 422)
            return {}
        if any(p.get("secret") for p in schema.get("properties", {}).values()) and \
                any(k in config for k, p in schema["properties"].items() if p.get("secret")):
            raise ServiceError("secret configuration values are not supported by this runtime (no encrypted secret storage)", 422)
        try:
            validate_against_schema(schema, config, "config")
        except ProtocolError as exc:
            raise ServiceError("invalid configuration: %s" % exc, 422) from None
        return config

    @staticmethod
    def _require_executable(manifest: dict) -> None:
        if manifest.get("execution", {}).get("mode") != "sandboxed":
            raise ServiceError("package is not executable: execution.mode must be 'sandboxed'", 422)

    # ------------------------------------------------------------------ lifecycle
    def install(self, actor: Actor, package: bytes, granted_permissions=(), granted_hosts=None, config=None) -> dict:
        self._need_admin(actor)
        res, manifest, _ = self._verify_or_reject(actor, package, "install")
        pid = manifest["id"]
        self._require_executable(manifest)
        if self.store.get_install(actor.org_id, pid):
            raise ServiceError("plugin already installed; use update", 409)
        grants = self._validate_grants(manifest, granted_permissions, granted_hosts)
        cfg = self._validate_config(manifest, config)
        sha = self.store.put_blob(bytes(package))
        now = self.clock()
        self.store.add_package(actor.org_id, pid, res.version, sha, res.publisher_id, res.key_id, actor.user_id, now)
        self.store.put_install(actor.org_id, pid, res.version, None, "disabled", "installed; not yet enabled", grants, cfg, now, actor.user_id)
        self._audit(actor, "installed", pid, version=res.version, sha256=sha, publisher=res.publisher_id,
                    key_id=res.key_id, granted=grants, warnings=res.warnings)
        return self.describe(actor, pid)

    def enable(self, actor: Actor, plugin_id: str) -> dict:
        self._need_admin(actor)
        inst = self._get_install(actor, plugin_id)
        try:
            self.gate.require()
        except IsolationUnavailable as exc:
            self._audit(actor, "enable_blocked", plugin_id, reason="isolation_unavailable")
            raise ServiceError("BLOCKED: isolation boundary not verified on this host: %s" % exc, 503) from None
        self._load_verified(actor, inst, "enable")
        self.store.set_status(actor.org_id, plugin_id, "enabled", "enabled by administrator", self.clock(), actor.user_id)
        self._audit(actor, "enabled", plugin_id, version=inst["active_version"])
        return self.describe(actor, plugin_id)

    def disable(self, actor: Actor, plugin_id: str) -> dict:
        self._need_admin(actor)
        self._get_install(actor, plugin_id)
        self.store.set_status(actor.org_id, plugin_id, "disabled", "disabled by administrator", self.clock(), actor.user_id)
        self._audit(actor, "disabled", plugin_id)
        return self.describe(actor, plugin_id)

    def uninstall(self, actor: Actor, plugin_id: str) -> dict:
        self._need_admin(actor)
        self._get_install(actor, plugin_id)
        shas = self.store.delete_plugin(actor.org_id, plugin_id)
        for sha in set(shas):
            if not self.store.blob_referenced(sha):
                self.store.delete_blob(sha)
        self._audit(actor, "uninstalled", plugin_id, removed_versions=len(shas))
        return {"plugin_id": plugin_id, "uninstalled": True}

    def update(self, actor: Actor, plugin_id: str, package: bytes, granted_permissions=(), granted_hosts=None, config=None) -> dict:
        self._need_admin(actor)
        inst = self._get_install(actor, plugin_id)
        res, manifest, _ = self._verify_or_reject(actor, package, "update", plugin_id)
        self._require_executable(manifest)
        if manifest["id"] != plugin_id:
            raise ServiceError("package is for a different plugin", 422)
        current = self.store.get_package(actor.org_id, plugin_id, inst["active_version"])
        if res.publisher_id != current["publisher_id"]:
            self._audit(actor, "update_rejected", plugin_id, reason="publisher_changed")
            raise ServiceError("publisher differs from the installed version", 403)
        if _version_tuple(res.version) <= _version_tuple(inst["active_version"]):
            raise ServiceError("update must be a higher version (use rollback to go back)", 409)
        grants = self._validate_grants(manifest, granted_permissions, granted_hosts)
        cfg = self._validate_config(manifest, config)
        sha = self.store.put_blob(bytes(package))
        now = self.clock()
        self.store.add_package(actor.org_id, plugin_id, res.version, sha, res.publisher_id, res.key_id, actor.user_id, now)
        added = sorted(set(grants["permissions"]) - set(inst["granted"]["permissions"]))
        self.store.put_install(actor.org_id, plugin_id, res.version, inst["active_version"], "disabled",
                               "updated; re-enable to run the isolation gate and verification again", grants, cfg, now, actor.user_id)
        self._audit(actor, "updated", plugin_id, from_version=inst["active_version"], to_version=res.version,
                    sha256=sha, permissions_added=added, granted=grants)
        return self.describe(actor, plugin_id)

    def rollback(self, actor: Actor, plugin_id: str) -> dict:
        self._need_admin(actor)
        inst = self._get_install(actor, plugin_id)
        prev = inst["previous_version"]
        if not prev:
            raise ServiceError("no previous version to roll back to", 409)
        probe_inst = dict(inst, active_version=prev)
        self._load_verified(actor, probe_inst, "rollback")        # a revoked/tampered old version is refused
        now = self.clock()
        self.store.put_install(actor.org_id, plugin_id, prev, None, "disabled", "rolled back; re-enable to run",
                               inst["granted"], inst["config"], now, actor.user_id)
        self._audit(actor, "rolled_back", plugin_id, from_version=inst["active_version"], to_version=prev)
        return self.describe(actor, plugin_id)

    # ------------------------------------------------------------------ queries
    def _get_install(self, actor: Actor, plugin_id: str) -> dict:
        inst = self.store.get_install(actor.org_id, plugin_id)
        if not inst:
            raise ServiceError("plugin not installed", 404)
        return inst

    def describe(self, actor: Actor, plugin_id: str) -> dict:
        inst = self._get_install(actor, plugin_id)
        pkg = self.store.get_package(actor.org_id, plugin_id, inst["active_version"])
        return {"plugin_id": plugin_id, "active_version": inst["active_version"], "previous_version": inst["previous_version"],
                "status": inst["status"], "status_reason": inst["status_reason"], "granted": inst["granted"],
                "publisher_id": pkg["publisher_id"], "key_id": pkg["key_id"], "package_sha256": pkg["sha256"],
                "config": inst["config"]}

    def list_installed(self, actor: Actor) -> list:
        return [self.describe(actor, i["plugin_id"]) for i in self.store.list_installs(actor.org_id)]

    def versions(self, actor: Actor, plugin_id: str) -> list:
        self._get_install(actor, plugin_id)
        return [{k: p[k] for k in ("version", "sha256", "publisher_id", "key_id", "installed_at")}
                for p in self.store.list_packages(actor.org_id, plugin_id)]

    def logs(self, actor: Actor, plugin_id: str, limit: int = 20) -> list:
        self._need_admin(actor)
        self._get_install(actor, plugin_id)
        return [{k: r[k] for k in ("id", "tool", "status", "exit_reason", "error", "started_at", "duration_ms", "log_text",
                                    "requested_by", "requested_kind", "backend", "mode", "cleanup_ok")}
                for r in self.store.list_executions(actor.org_id, plugin_id, min(limit, 100))]

    def audit_events(self, actor: Actor, plugin_id: str | None = None, limit: int = 100) -> list:
        self._need_admin(actor)
        return self.store.list_audit(actor.org_id, plugin_id, min(limit, 500))

    # ------------------------------------------------------------------ verified package loading
    def _load_verified(self, actor: Actor, inst: dict, action: str):
        pkg = self.store.get_package(actor.org_id, inst["plugin_id"], inst["active_version"])
        blob = self.store.get_blob(pkg["sha256"]) if pkg else None
        if blob is None:
            self._audit(actor, action + "_refused", inst["plugin_id"], reason="blob_missing_or_corrupt")
            raise ServiceError("stored package is missing or failed its integrity check", 409)
        try:
            res, manifest, entries = self._verify(blob)
        except PluginSecurityError as exc:
            self._audit(actor, action + "_refused", inst["plugin_id"], reason=exc.code)
            if exc.code == "revoked":
                self.store.set_status(actor.org_id, inst["plugin_id"], "disabled", "auto-disabled: " + str(exc)[:150], self.clock(), "system")
            raise ServiceError("verification failed: %s" % exc.code, 403) from None
        except Exception as exc:
            self._audit(actor, action + "_refused", inst["plugin_id"], reason="verification_unavailable")
            raise ServiceError("verification unavailable: %s" % type(exc).__name__, 503) from None
        if (res.package_sha256 and res.version != inst["active_version"]) or res.plugin_id != inst["plugin_id"]:
            raise ServiceError("stored package does not match its record", 409)
        return res, manifest, entries

    # ------------------------------------------------------------------ approvals
    @staticmethod
    def _input_hash(inp: dict) -> str:
        return hashlib.sha256(canonical_json(inp)).hexdigest()

    def approve(self, actor: Actor, approval_id: str) -> dict:
        return self._decide(actor, approval_id, "approved")

    def deny(self, actor: Actor, approval_id: str) -> dict:
        return self._decide(actor, approval_id, "denied")

    def _decide(self, actor: Actor, approval_id: str, status: str) -> dict:
        if actor.kind != "user" or actor.role != "admin":
            self._audit(actor, "approval_decision_refused", "", approval=approval_id, reason="not_a_human_admin")
            raise ServiceError("only a human administrator may decide approvals; agents cannot grant themselves permissions", 403)
        ap = self.store.get_approval(actor.org_id, approval_id)
        if not ap:
            raise ServiceError("approval not found", 404)
        if not self.store.decide_approval(actor.org_id, approval_id, status, actor.user_id, self.clock(), self.clock()):
            raise ServiceError("approval is not pending (already decided, consumed or expired)", 409)
        self._audit(actor, "approval_" + status, ap["plugin_id"], approval=approval_id, tool=ap["tool"],
                    requested_by=ap["requested_by"])
        return {"approval_id": approval_id, "status": status}

    def list_approvals(self, actor: Actor, status: str | None = None) -> list:
        self._need_admin(actor)
        return self.store.list_approvals(actor.org_id, status)

    # ------------------------------------------------------------------ execution
    def execute(self, actor: Actor, plugin_id: str, tool_name: str, tool_input: dict, approval_id: str | None = None) -> dict:
        inst = self._get_install(actor, plugin_id)
        if inst["status"] != "enabled":
            raise ServiceError("plugin is not enabled (%s)" % inst["status_reason"], 409)
        res, manifest, entries = self._load_verified(actor, inst, "execute")
        try:
            report = self.gate.require()
        except IsolationUnavailable as exc:
            self._audit(actor, "execute_blocked", plugin_id, reason="isolation_unavailable")
            raise ServiceError("BLOCKED: isolation boundary not verified on this host: %s" % exc, 503) from None
        tool = next((t for t in manifest.get("tools", []) if t["name"] == tool_name), None)
        if tool is None:
            raise ServiceError("unknown tool", 404)
        try:
            validate_against_schema(tool["input_schema"], tool_input, "input")
        except ProtocolError as exc:
            raise ServiceError("invalid input: %s" % exc, 422) from None
        ihash = self._input_hash(tool_input)

        if tool["requires_approval"]:
            if not approval_id:
                aid = "apr_" + secrets.token_hex(12)
                now = self.clock()
                self.store.add_approval({"id": aid, "org_id": actor.org_id, "plugin_id": plugin_id, "version": res.version,
                                         "package_sha256": res.package_sha256, "tool": tool_name, "input_sha256": ihash,
                                         "requested_by": actor.user_id, "requested_kind": actor.kind, "requested_at": now,
                                         "expires_at": now + APPROVAL_TTL_SECONDS})
                self._audit(actor, "approval_requested", plugin_id, approval=aid, tool=tool_name, input_sha256=ihash)
                return {"status": "approval_required", "approval_id": aid, "expires_in": APPROVAL_TTL_SECONDS,
                        "message": "a human administrator must approve this exact call"}
            ap = self.store.get_approval(actor.org_id, approval_id)
            bound = ap and (ap["plugin_id"], ap["version"], ap["package_sha256"], ap["tool"], ap["input_sha256"]) == \
                (plugin_id, res.version, res.package_sha256, tool_name, ihash)
            if not bound or not self.store.consume_approval(actor.org_id, approval_id, self.clock()):
                self._audit(actor, "execute_refused", plugin_id, reason="approval_invalid", approval=approval_id)
                raise ServiceError("approval is missing, not approved, expired, already used or does not match this exact call", 403)

        try:
            policy = build_policy(manifest, tool, set(inst["granted"]["permissions"]), set(inst["granted"]["hosts"]) or None)
        except PolicyError as exc:
            self._audit(actor, "execute_refused", plugin_id, reason="policy", detail=str(exc)[:200])
            raise ServiceError("policy denied: %s" % exc, 403) from None

        if not self._sem.acquire(blocking=False):
            raise ServiceError("runtime busy; try again", 429)
        with self._org_lock:
            if self._org_running.get(actor.org_id, 0) >= self.max_per_org:
                self._sem.release()
                raise ServiceError("organisation concurrency limit reached", 429)
            self._org_running[actor.org_id] = self._org_running.get(actor.org_id, 0) + 1
        started = self.clock()
        try:
            egress = self.egress_factory(policy.egress_hosts) if policy.egress_hosts else None
            if egress is not None:
                egress.max_calls = min(egress.max_calls, policy.max_egress_calls)
            raw = self.gate.backend.run(policy, entries, {"input": tool_input, "ctx": {
                "plugin_id": plugin_id, "version": res.version, "tool": tool_name, "config": inst["config"]}}, egress=egress)
        except IsolationUnavailable as exc:
            self._audit(actor, "execute_blocked", plugin_id, reason="isolation_unavailable")
            raise ServiceError("BLOCKED: %s" % exc, 503) from None
        except ExecutionFailed as exc:
            raise ServiceError("execution failed: %s" % exc, 429) from None
        finally:
            with self._org_lock:
                self._org_running[actor.org_id] -= 1
            self._sem.release()

        status, output, error = "failed", None, raw.error
        if raw.ok:
            try:
                validate_against_schema(tool["output_schema"], raw.output, "output")
                status, output, error = "succeeded", raw.output, ""
            except ProtocolError as exc:
                status, error = "invalid_output", "plugin output rejected: %s" % exc
        elif raw.exit_reason == "timeout":
            status = "timeout"
        eid = "exe_" + secrets.token_hex(12)
        out_bytes = len(canonical_json(output)) if output is not None else 0
        self.store.add_execution({
            "id": eid, "org_id": actor.org_id, "plugin_id": plugin_id, "version": res.version, "tool": tool_name,
            "status": status, "exit_reason": raw.exit_reason, "error": error[:300], "started_at": started,
            "duration_ms": raw.duration_ms, "output_bytes": out_bytes, "requested_by": actor.user_id,
            "requested_kind": actor.kind, "approval_id": approval_id, "backend": self.gate.backend.name, "mode": raw.mode,
            "log_text": raw.logs[:MAX_LOG_CHARS], "egress_json": __import__("json").dumps(raw.egress_audit)[:8000],
            "cleanup_ok": 1 if raw.cleanup_ok else 0})
        self._audit(actor, "executed", plugin_id, execution=eid, tool=tool_name, status=status, exit_reason=raw.exit_reason,
                    duration_ms=raw.duration_ms, input_sha256=ihash, output_bytes=out_bytes, approval=approval_id,
                    egress_calls=len(raw.egress_audit), cleanup_ok=raw.cleanup_ok)
        return {"execution_id": eid, "status": status, "output": output, "error": error, "duration_ms": raw.duration_ms,
                "output_trust": "untrusted-plugin-output", "isolation": {"backend": self.gate.backend.name, "mode": raw.mode,
                                                                         "verified": report.isolation_verified}}

    # ================================================================== Step 3: marketplace / management support
    # Everything below is additive. It reuses the Step-2 verification chain, isolation gate, store and audit log;
    # it never adds an execution path and never weakens an existing check.

    REQUEST_TTL_SECONDS = 7 * 24 * 3600
    _STAGES = ("archive", "manifest", "integrity", "trust", "signature", "revocation")
    _STAGE_LABELS = {"archive": "Archive safety", "manifest": "Manifest validity", "integrity": "Package integrity (SHA-256)",
                     "signature": "Ed25519 signature", "trust": "Publisher / signing-key trust", "revocation": "Revocation status"}
    _CODE_STAGE = {"archive_unsafe": "archive", "manifest_invalid": "manifest", "integrity_failed": "integrity",
                   "signature_invalid": "signature", "untrusted": "trust", "revoked": "revocation",
                   "revocation_list_invalid": "revocation"}
    REFUSAL_SUFFIXES = ("_rejected", "_refused", "_blocked")

    @staticmethod
    def _need_human(actor: Actor) -> None:
        if actor.kind != "user" or not actor.org_id:
            raise ServiceError("a human organisation member is required", 403)

    def _verification_of(self, package: bytes):
        """Non-raising, side-effect-free verification summary for DISPLAY. Returns (summary, manifest_or_None).

        The summary never reports a check as passed unless the full Step-1 chain actually passed: on any failure
        the failing stage is 'fail' and every later stage is 'not_evaluated' (never optimistically 'pass')."""
        def checks(states):
            return [{"id": st, "label": self._STAGE_LABELS[st], "status": states.get(st, "not_evaluated")} for st in self._STAGES]

        def failure_states(code, message):
            """What had ACTUALLY run when verification stopped. Real order (package.verify_package): archive -> manifest ->
            integrity -> signature structure -> trust lookup -> signature cryptography -> revocation. A stage that did not
            run is 'not_evaluated', never 'pass'."""
            ran = {"archive": "pass", "manifest": "pass", "integrity": "pass"}
            if code == "archive_unsafe":
                return {"archive": "fail"}
            if code == "manifest_invalid":
                return {"archive": "pass", "manifest": "fail"}
            if code == "integrity_failed":
                return dict(ran, integrity="fail")
            if code == "untrusted":
                return dict(ran, trust="fail")
            if code == "signature_invalid":
                crypto_stage = "verification failed" in message             # trust lookup already succeeded
                return dict(ran, signature="fail", **({"trust": "pass"} if crypto_stage else {}))
            if code == "revoked":
                return dict(ran, trust="pass", signature="pass", revocation="fail")
            if code == "revocation_list_invalid":                            # list is loaded before any stage runs
                return {"revocation": "fail"}
            return {}
        try:
            res, manifest, _ = self._verify(package)
        except PluginSecurityError as exc:
            return ({"status": "failed", "code": exc.code, "message": str(exc)[:240], "checks": checks(failure_states(exc.code, str(exc))),
                     "revoked": exc.code == "revoked", "warnings": []}, None)
        except Exception as exc:                                  # e.g. revocation source unreadable => fail closed
            return ({"status": "unavailable", "code": "verification_unavailable",
                     "message": "verification could not be completed (%s)" % type(exc).__name__,
                     "checks": checks({"revocation": "unavailable"}), "revoked": False, "warnings": []}, None)
        return ({"status": "verified", "code": "", "message": "", "checks": checks({st: "pass" for st in self._STAGES}), "revoked": False,
                 "warnings": list(res.warnings), "package_sha256": res.package_sha256, "key_id": res.key_id,
                 "publisher_id": res.publisher_id, "publisher_name": res.publisher_name, "file_count": res.file_count,
                 "revocation_checked": res.revocation_checked}, manifest)

    @staticmethod
    def _satisfies(version: str, rng: str) -> bool:
        try:
            v = _version_tuple(version)
            for part in rng.split(","):
                op = "=" if part[0] == "=" else part[:2] if part[:2] in (">=", "<=") else part[0]
                want = _version_tuple(part[len(op):])
                ok = {">=": v >= want, "<=": v <= want, ">": v > want, "<": v < want, "=": v == want}[op]
                if not ok:
                    return False
            return True
        except Exception:
            return False

    def _manifest_summary(self, actor: Actor, manifest: dict) -> dict:
        perms = []
        for p in manifest.get("permissions", []):
            name = p["name"]
            perms.append({"name": name, "reason": p.get("reason", ""), "hosts": list(p.get("hosts", [])) if "hosts" in p else None,
                          "sensitive": name.startswith(("network:", "filesystem:"))})
        deps = []
        for d in manifest.get("dependencies", []):
            inst = self.store.get_install(actor.org_id, d["id"])
            deps.append({"id": d["id"], "range": d["range"], "installed": bool(inst),
                         "installed_version": inst["active_version"] if inst else None,
                         "satisfied": bool(inst) and self._satisfies(inst["active_version"], d["range"]),
                         "enforced": False})
        comp = manifest.get("compatibility", {})
        mv = comp.get("min_platform_version")
        return {
            "id": manifest["id"], "name": manifest.get("name", manifest["id"]), "version": manifest["version"],
            "description": manifest.get("description", ""), "category": manifest.get("category"),
            "publisher": dict(manifest.get("publisher", {})), "capabilities": list(manifest.get("capabilities", [])),
            "permissions": perms,
            "tools": [{"name": t["name"], "description": t.get("description", ""), "permissions": list(t.get("permissions", [])),
                       "requires_approval": bool(t.get("requires_approval"))} for t in manifest.get("tools", [])],
            "dependencies": deps,
            "config_schema": manifest.get("config_schema"),
            "compatibility": {"platform_api": comp.get("platform_api"), "min_platform_version": mv,
                              "platform_version": self.platform_version,
                              "compatible": None if (mv is None or not self.platform_version) else
                              self._satisfies(self.platform_version, ">=" + mv)},
            "execution": {"mode": manifest.get("execution", {}).get("mode"),
                          "runtime": manifest.get("execution", {}).get("runtime"),
                          "limits": manifest.get("execution", {}).get("limits")},
        }

    def _gate_summary(self) -> dict:
        rep = self.gate.report()
        return {"available": rep.available, "isolation_verified": rep.isolation_verified, "mode": rep.mode,
                "backend": rep.backend, "reason": rep.reason, "failed_checks": list(rep.failed)}

    def _availability(self, inst: dict, verification: dict, gate: dict) -> dict:
        reasons = []
        if inst["status"] != "enabled":
            reasons.append({"code": "disabled", "message": "Plugin is disabled: %s" % (inst["status_reason"] or "not enabled")})
        if verification["status"] == "failed":
            reasons.append({"code": verification["code"], "message": "Package verification failed: %s" % verification["message"]})
        elif verification["status"] == "unavailable":
            reasons.append({"code": "verification_unavailable", "message": verification["message"]})
        if not gate["isolation_verified"]:
            reasons.append({"code": "isolation_gate", "message": "Isolation gate not verified on this host: %s" % (gate["reason"] or "self-test failed")})
        return {"available": not reasons, "reasons": reasons}

    # ------------------------------------------------------------------ pre-install review
    def inspect_package(self, actor: Actor, package: bytes) -> dict:
        """Verify an uploaded package WITHOUT storing or installing it, and describe what it would be allowed to do."""
        self._need_human(actor)
        if not isinstance(package, (bytes, bytearray)) or not package or len(package) > MAX_PACKAGE_BYTES:
            self._audit(actor, "inspect_rejected", "", reason="package_size")
            raise ServiceError("package missing or too large", 413)
        package = bytes(package)
        sha = hashlib.sha256(package).hexdigest()
        verification, manifest = self._verification_of(package)
        if manifest is None:
            self._audit(actor, "inspect_rejected", "", reason=verification["code"], sha256=sha)
            return {"eligible": False, "package_sha256": sha, "verification": verification, "manifest": None,
                    "blockers": [{"code": verification["code"], "message": verification["message"]}],
                    "installed": None, "isolation_gate": self._gate_summary(),
                    "note": "Nothing was installed. Package content is not displayed because it could not be verified."}
        summary = self._manifest_summary(actor, manifest)
        blockers = []
        if summary["execution"]["mode"] != "sandboxed":
            blockers.append({"code": "not_executable", "message": "Metadata-only package (execution.mode is '%s'); the runtime installs only sandboxed packages." % summary["execution"]["mode"]})
        inst = self.store.get_install(actor.org_id, manifest["id"])
        installed = None
        if inst:
            cur = self.store.get_package(actor.org_id, manifest["id"], inst["active_version"])
            newer = _version_tuple(manifest["version"]) > _version_tuple(inst["active_version"])
            same_pub = bool(cur) and cur["publisher_id"] == verification["publisher_id"]
            installed = {"version": inst["active_version"], "status": inst["status"], "can_update": newer and same_pub,
                         "reason": "" if newer and same_pub else
                         ("publisher differs from the installed version" if not same_pub else "package is not a higher version")}
            blockers.append({"code": "already_installed", "message": "Already installed (v%s); use update." % inst["active_version"]})
        pending = self.store.pending_request_for(actor.org_id, manifest["id"])
        if pending:
            blockers.append({"code": "request_pending", "message": "An install request for this plugin is already pending."})
        self._audit(actor, "package_inspected", manifest["id"], version=manifest["version"], sha256=sha, eligible=not blockers)
        return {"eligible": not blockers, "package_sha256": sha, "verification": verification, "manifest": summary,
                "blockers": blockers, "installed": installed, "isolation_gate": self._gate_summary(),
                "note": "Inspection never installs or runs the package."}

    # ------------------------------------------------------------------ install requests (member -> administrator)
    def _release_blob(self, sha: str) -> None:
        if not self.store.blob_referenced(sha):
            self.store.delete_blob(sha)

    def _expire_requests(self, org_id: str) -> None:
        for row in self.store.expire_requests(org_id, self.clock()):
            self._release_blob(row["package_sha256"])
            self.store.append_audit(org_id, self.clock(), "system", "system", "install_request_expired", "", {"request": row["id"]})

    def request_install(self, actor: Actor, package: bytes, requested_permissions=(), requested_hosts=None, config=None) -> dict:
        self._need_human(actor)
        res, manifest, _ = self._verify_or_reject(actor, package, "install_request")
        pid = manifest["id"]
        self._require_executable(manifest)
        if self.store.get_install(actor.org_id, pid):
            raise ServiceError("plugin already installed; an administrator can update it", 409)
        self._expire_requests(actor.org_id)
        if self.store.pending_request_for(actor.org_id, pid):
            raise ServiceError("an install request for this plugin is already pending", 409)
        grants = self._validate_grants(manifest, requested_permissions, requested_hosts)     # may only request what is declared
        cfg = self._validate_config(manifest, config)
        sha = self.store.put_blob(bytes(package))
        now = self.clock()
        rid = "req_" + secrets.token_hex(12)
        self.store.add_request({"id": rid, "org_id": actor.org_id, "plugin_id": pid, "version": res.version, "package_sha256": sha,
                                "publisher_id": res.publisher_id,
                                "requested_json": __import__("json").dumps({"permissions": grants["permissions"],
                                                                            "hosts": grants["hosts"] or None, "config": cfg}, sort_keys=True),
                                "requested_by": actor.user_id, "requested_kind": actor.kind, "requested_at": now,
                                "expires_at": now + self.REQUEST_TTL_SECONDS})
        self._audit(actor, "install_requested", pid, request=rid, version=res.version, sha256=sha,
                    publisher=res.publisher_id, requested=grants)
        return self.store.get_request(actor.org_id, rid)

    def list_requests(self, actor: Actor, status: str | None = None) -> list:
        self._need_human(actor)
        self._expire_requests(actor.org_id)
        mine = None if actor.role == "admin" else actor.user_id          # members only ever see their own requests
        return self.store.list_requests(actor.org_id, status, mine)

    def approve_request(self, actor: Actor, request_id: str, granted_permissions=None, granted_hosts=None) -> dict:
        if actor.kind != "user" or actor.role != "admin":
            self._audit(actor, "install_request_decision_refused", "", request=request_id, reason="not_a_human_admin")
            raise ServiceError("only a human administrator may decide install requests; members and agents cannot approve", 403)
        self._expire_requests(actor.org_id)
        rq = self.store.get_request(actor.org_id, request_id)
        if not rq:
            raise ServiceError("request not found", 404)
        if rq["requested_by"] == actor.user_id:
            self._audit(actor, "install_request_decision_refused", rq["plugin_id"], request=request_id, reason="self_approval")
            raise ServiceError("you cannot approve your own request; ask another administrator (or install directly as an administrator)", 403)
        if rq["status"] != "pending":
            raise ServiceError("request is not pending (%s)" % rq["status"], 409)
        asked = rq["requested"]
        perms = list(asked["permissions"]) if granted_permissions is None else list(granted_permissions)
        if not set(perms) <= set(asked["permissions"]):
            raise ServiceError("an approval can only grant permissions that were requested (it may grant fewer)", 422)
        hosts = asked["hosts"] if granted_hosts is None else list(granted_hosts)
        if hosts and asked["hosts"] and not set(hosts) <= set(asked["hosts"]):
            raise ServiceError("granted hostnames must be a subset of the requested hostnames", 422)
        blob = self.store.get_blob(rq["package_sha256"])
        if blob is None:
            self.store.decide_request(actor.org_id, request_id, "failed", actor.user_id, self.clock(), "stored package missing or corrupt")
            self._audit(actor, "install_request_failed", rq["plugin_id"], request=request_id, reason="blob_missing_or_corrupt")
            raise ServiceError("stored package is missing or failed its integrity check", 409)
        # claim atomically BEFORE installing so a concurrent double-approval can never install twice
        if not self.store.decide_request(actor.org_id, request_id, "approved", actor.user_id, self.clock(),
                                         "approved by administrator", now=self.clock()):
            raise ServiceError("request is not pending (already decided or expired)", 409)
        try:
            out = self.install(actor, blob, perms, hosts, asked["config"])     # full re-verification with a fresh revocation list
        except ServiceError as exc:
            self.store.fail_request(actor.org_id, request_id, "install failed at approval: %s" % exc)
            self._audit(actor, "install_request_failed", rq["plugin_id"], request=request_id, reason=str(exc)[:200])
            raise
        self._audit(actor, "install_request_approved", rq["plugin_id"], request=request_id, requested_by=rq["requested_by"],
                    granted={"permissions": sorted(perms), "hosts": hosts})
        return {"request": self.store.get_request(actor.org_id, request_id), "plugin": out}

    def deny_request(self, actor: Actor, request_id: str, note: str = "") -> dict:
        if actor.kind != "user" or actor.role != "admin":
            self._audit(actor, "install_request_decision_refused", "", request=request_id, reason="not_a_human_admin")
            raise ServiceError("only a human administrator may decide install requests", 403)
        self._expire_requests(actor.org_id)
        rq = self.store.get_request(actor.org_id, request_id)
        if not rq:
            raise ServiceError("request not found", 404)
        if not self.store.decide_request(actor.org_id, request_id, "denied", actor.user_id, self.clock(), note or "denied by administrator", now=self.clock()):
            raise ServiceError("request is not pending (%s)" % rq["status"], 409)
        self._release_blob(rq["package_sha256"])
        self._audit(actor, "install_request_denied", rq["plugin_id"], request=request_id, requested_by=rq["requested_by"], note=(note or "")[:200])
        return self.store.get_request(actor.org_id, request_id)

    def cancel_request(self, actor: Actor, request_id: str) -> dict:
        self._need_human(actor)
        rq = self.store.get_request(actor.org_id, request_id)
        if not rq:
            raise ServiceError("request not found", 404)
        if actor.role != "admin" and rq["requested_by"] != actor.user_id:
            raise ServiceError("only the requester or an administrator may cancel a request", 403)
        if not self.store.decide_request(actor.org_id, request_id, "cancelled", actor.user_id, self.clock(), "cancelled", now=None):
            raise ServiceError("request is not pending (%s)" % rq["status"], 409)
        self._release_blob(rq["package_sha256"])
        self._audit(actor, "install_request_cancelled", rq["plugin_id"], request=request_id)
        return self.store.get_request(actor.org_id, request_id)

    # ------------------------------------------------------------------ configure / detail / overview / failures
    def configure(self, actor: Actor, plugin_id: str, config: dict) -> dict:
        self._need_admin(actor)
        inst = self._get_install(actor, plugin_id)
        _, manifest, _ = self._load_verified(actor, inst, "configure")      # a revoked / tampered package cannot be reconfigured
        cfg = self._validate_config(manifest, config)
        self.store.set_config(actor.org_id, plugin_id, cfg, self.clock(), actor.user_id)
        self._audit(actor, "configured", plugin_id, version=inst["active_version"], keys=sorted(cfg))
        return self.describe(actor, plugin_id)

    def detail(self, actor: Actor, plugin_id: str) -> dict:
        inst = self._get_install(actor, plugin_id)
        base = self.describe(actor, plugin_id)
        pkg = self.store.get_package(actor.org_id, plugin_id, inst["active_version"])
        blob = self.store.get_blob(pkg["sha256"]) if pkg else None
        if blob is None:
            verification, manifest = ({"status": "failed", "code": "blob_missing_or_corrupt",
                                       "message": "stored package is missing or failed its SHA-256 check", "revoked": False, "warnings": [],
                                       "checks": [{"id": s, "label": self._STAGE_LABELS[s], "status": "fail" if s == "integrity" else "not_evaluated"} for s in self._STAGES]}, None)
        else:
            verification, manifest = self._verification_of(blob)
        summary = self._manifest_summary(actor, manifest) if manifest else None
        gate = self._gate_summary()
        declared = {p["name"] for p in summary["permissions"]} if summary else set()
        versions = [dict(v, active=v["version"] == inst["active_version"], previous=v["version"] == inst["previous_version"])
                    for v in self.versions(actor, plugin_id)]
        return dict(base, name=summary["name"] if summary else plugin_id, manifest=summary, verification=verification,
                    ungranted_permissions=sorted(declared - set(inst["granted"]["permissions"])),
                    execution=self._availability(inst, verification, gate), isolation_gate=gate, versions=versions,
                    can_rollback=bool(inst["previous_version"]), updated_at=inst["updated_at"], updated_by=inst["updated_by"],
                    entry_type="executable")

    def overview(self, actor: Actor) -> dict:
        self._need_human(actor)
        self._expire_requests(actor.org_id)
        admin = actor.role == "admin"
        gate = self._gate_summary()
        installed = []
        for inst in self.store.list_installs(actor.org_id):
            d = self.detail(actor, inst["plugin_id"])
            installed.append({"plugin_id": d["plugin_id"], "name": d["name"], "active_version": d["active_version"], "status": d["status"],
                              "publisher_id": d["publisher_id"], "verification": {k: d["verification"][k] for k in ("status", "code", "message", "checks", "revoked")},
                              "execution": d["execution"]})
        out = {"viewer": {"role": actor.role, "can_administer": admin}, "isolation_gate": gate, "installed": installed,
               "pending_requests": len(self.store.list_requests(actor.org_id, "pending", None if admin else actor.user_id)),
               "execution_policy": "Plugins run only inside a verified isolation boundary; otherwise execution is BLOCKED."}
        if admin:
            ok, why = self.store.verify_audit_chain(actor.org_id)
            out["pending_approvals"] = len(self.store.list_approvals(actor.org_id, "pending"))
            out["audit_chain"] = {"intact": ok, "detail": why}
        return out

    def failures(self, actor: Actor, limit: int = 50) -> dict:
        self._need_admin(actor)
        limit = max(1, min(limit, 200))
        ex = [{k: r[k] for k in ("id", "plugin_id", "version", "tool", "status", "exit_reason", "error", "started_at",
                                 "requested_by", "requested_kind", "backend", "mode")} for r in self.store.list_failed_executions(actor.org_id, limit)]
        ref = [e for e in self.store.list_audit(actor.org_id, None, 500)
               if e["action"].endswith(self.REFUSAL_SUFFIXES) or e["action"] in ("approval_decision_refused",)][:limit]
        return {"failed_executions": ex, "refusals": ref}
