"""Plugin manifest schema v2 (strict) with backward-compatible v1 dispatch.

* A manifest **without** ``schema_version`` is a legacy v1 manifest and is
  validated by :func:`app.plugins.validate_manifest` exactly as before.
* A manifest with ``"schema_version": 2`` is validated here. Unknown fields,
  duplicate keys, oversize documents, and inconsistent declarations are rejected.

Declaring ``execution.mode = "sandboxed"`` is a *declaration only*. It does not
enable execution: running a plugin additionally requires signature/trust/revocation verification, administrator
grants and the runtime isolation gate (see app/plugins/runtime).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import urlsplit

from . import SEMVER_RE, validate_manifest as validate_manifest_v1
from .canonical import strict_json_loads
from .errors import ManifestError

MAX_MANIFEST_BYTES = 64 * 1024
SCHEMA_VERSION = 2

ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
PROP_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
EVENT_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){1,3}$")
HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
LICENSE_RE = re.compile(r"^[A-Za-z0-9.+-]{1,64}$")
RANGE_RE = re.compile(r"^(>=|<=|>|<|=)(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
ENTRYPOINT_RE = re.compile(r"^[A-Za-z0-9_@+-][A-Za-z0-9._@+/-]{0,150}$")

ALLOWED_KEYS = frozenset({
    "schema_version", "id", "name", "version", "publisher", "description", "category",
    "license", "homepage", "execution", "entrypoint", "capabilities", "permissions",
    "config_schema", "dependencies", "tools", "events", "compatibility",
})
CAPABILITIES = frozenset({
    "read_logs", "read_incidents", "read_repository_metadata", "emit_webhook",
    "tool_provider", "event_subscriber",
})
# capability -> permission that must be declared alongside it
CAPABILITY_PERMISSION = {
    "read_logs": "logs:read",
    "read_incidents": "incidents:read",
    "read_repository_metadata": "repository:metadata:read",
    "emit_webhook": "webhook:emit",
}
PERMISSIONS = frozenset({
    "logs:read", "incidents:read", "repository:metadata:read", "webhook:emit",
    "network:egress", "filesystem:workspace", "database:read",
})
SIDE_EFFECT_PERMISSIONS = frozenset({"webhook:emit", "network:egress", "filesystem:workspace"})
EXECUTION_MODES = frozenset({"disabled", "declarative", "sandboxed"})
RUNTIMES = frozenset({"python3.12", "node22"})
SCALAR_TYPES = frozenset({"string", "integer", "number", "boolean"})
EXEC_LIMIT_MAX = {"cpu_seconds": 60, "memory_mb": 512, "timeout_seconds": 60, "output_kb": 1024}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _text(v: Any, limit: int, *, min_len: int = 1) -> bool:
    if not isinstance(v, str) or not (min_len <= len(v.strip()) and len(v) <= limit):
        return False
    return not any(unicodedata.category(c) in ("Cc", "Cf") for c in v)


def _keys(obj: Any, path: str, allowed: set | frozenset, required: set, errors: list[str]) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{path} must be an object")
        return False
    extra = set(obj) - allowed
    if extra:
        errors.append(f"{path}: unsupported fields: " + ", ".join(sorted(map(str, extra))))
    for k in sorted(required - set(obj)):
        errors.append(f"{path}.{k} is required")
    return True


def _value_matches(t: str, v: Any) -> bool:
    return ((t == "string" and isinstance(v, str)) or (t == "integer" and _is_int(v))
            or (t == "number" and isinstance(v, (int, float)) and not isinstance(v, bool))
            or (t == "boolean" and isinstance(v, bool)))


def validate_schema_subset(schema: Any, path: str, errors: list[str], *, allow_secret: bool = False) -> set[str]:
    """Validate the restricted JSON-Schema subset used for config/tool schemas.

    Only a top-level object with scalar (or array-of-scalar) properties is allowed.
    Returns the set of property names (for cross-checking).
    """
    names: set[str] = set()
    if not _keys(schema, path, {"type", "properties", "required"}, {"type", "properties"}, errors):
        return names
    if schema.get("type") != "object":
        errors.append(f"{path}.type must be 'object'")
    props = schema.get("properties")
    if not isinstance(props, dict) or len(props) > 32:
        errors.append(f"{path}.properties must be an object with at most 32 entries")
        return names
    for pname, p in props.items():
        pp = f"{path}.properties.{pname}"
        if not isinstance(pname, str) or not PROP_RE.fullmatch(pname):
            errors.append(f"{pp}: invalid property name")
            continue
        names.add(pname)
        allowed = {"type", "title", "description", "default", "enum", "minimum", "maximum",
                   "maxLength", "items"}
        if allow_secret:
            allowed = allowed | {"secret"}
        if not _keys(p, pp, allowed, {"type"}, errors):
            continue
        t = p.get("type")
        if t == "array":
            items = p.get("items")
            if not isinstance(items, dict) or set(items) != {"type"} or items.get("type") not in SCALAR_TYPES:
                errors.append(f"{pp}.items must be {{'type': <scalar>}}")
            if "default" in p or "enum" in p:
                errors.append(f"{pp}: default/enum not supported on arrays")
        elif t not in SCALAR_TYPES:
            errors.append(f"{pp}.type must be one of {sorted(SCALAR_TYPES)} or 'array'")
            continue
        if "title" in p and not _text(p["title"], 80):
            errors.append(f"{pp}.title invalid")
        if "description" in p and not _text(p["description"], 300):
            errors.append(f"{pp}.description invalid")
        if "secret" in p and not isinstance(p["secret"], bool):
            errors.append(f"{pp}.secret must be boolean")
        if "maxLength" in p and (t != "string" or not _is_int(p["maxLength"]) or not 1 <= p["maxLength"] <= 10000):
            errors.append(f"{pp}.maxLength invalid")
        for bound in ("minimum", "maximum"):
            if bound in p and (t not in ("integer", "number") or not _value_matches("number", p[bound])
                               or abs(p[bound]) > 1e12):
                errors.append(f"{pp}.{bound} invalid")
        if "enum" in p:
            e = p["enum"]
            if (not isinstance(e, list) or not 1 <= len(e) <= 32 or t not in SCALAR_TYPES
                    or any(not _value_matches(t, x) for x in e)
                    or len({repr(x) for x in e}) != len(e)):
                errors.append(f"{pp}.enum invalid")
        if "default" in p and t in SCALAR_TYPES:
            d = p["default"]
            if not _value_matches(t, d):
                errors.append(f"{pp}.default does not match type")
            elif isinstance(d, str) and len(d) > 1000:
                errors.append(f"{pp}.default too long")
            if p.get("secret") is True:
                errors.append(f"{pp}: secret properties must not have defaults")
    req = schema.get("required", [])
    if (not isinstance(req, list) or len(req) > 32 or any(not isinstance(r, str) for r in req)
            or len(set(req)) != len(req) or not set(req) <= names):
        errors.append(f"{path}.required must list unique declared property names")
    return names


def _validate_permissions(perms: Any, errors: list[str]) -> set[str]:
    names: set[str] = set()
    if not isinstance(perms, list) or len(perms) > 16:
        errors.append("permissions must be a list of at most 16 objects")
        return names
    for i, p in enumerate(perms):
        path = f"permissions[{i}]"
        if not _keys(p, path, {"name", "reason", "hosts"}, {"name", "reason"}, errors):
            continue
        n = p.get("name")
        if n not in PERMISSIONS:
            errors.append(f"{path}.name is not a supported permission")
            continue
        if n in names:
            errors.append(f"{path}.name duplicates an earlier permission")
        names.add(n)
        if not _text(p.get("reason"), 200):
            errors.append(f"{path}.reason must explain why the permission is needed (<=200 chars)")
        hosts = p.get("hosts")
        if n == "network:egress":
            if (not isinstance(hosts, list) or not 1 <= len(hosts) <= 8
                    or any(not isinstance(h, str) or not HOST_RE.fullmatch(h) for h in hosts)
                    or len(set(hosts)) != len(hosts)):
                errors.append(f"{path}.hosts must be 1-8 unique lowercase DNS names (no wildcards, no IP literals)")
        elif hosts is not None:
            errors.append(f"{path}.hosts is only valid for network:egress")
    return names


def _version_tuple(v: str):
    core = v.split("+")[0].split("-")[0]
    return tuple(int(x) for x in core.split("."))


def validate_manifest_v2(m: Any) -> list[str]:
    """Return a list of validation errors (empty means valid). Never raises."""
    errors: list[str] = []
    try:
        _validate(m, errors)
    except Exception:  # defence in depth: malformed data must never crash callers
        errors.append("manifest could not be processed safely")
    return errors


def _validate(m: Any, errors: list[str]) -> None:
    if not _keys(m, "manifest", ALLOWED_KEYS,
                 {"schema_version", "id", "name", "version", "publisher", "description",
                  "execution", "capabilities", "permissions", "compatibility"}, errors):
        return
    if not _is_int(m.get("schema_version")) or m.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version must be the integer 2")
    pid = m.get("id")
    if not isinstance(pid, str) or not ID_RE.fullmatch(pid):
        errors.append("id must match ^[a-z][a-z0-9-]{2,63}$")
    if "name" in m and not _text(m["name"], 120):
        errors.append("name must be 1-120 printable characters")
    ver = m.get("version")
    if not isinstance(ver, str) or not SEMVER_RE.fullmatch(ver) or len(ver) > 64:
        errors.append("version must be a valid semantic version")
    pub = m.get("publisher")
    if _keys(pub, "publisher", {"id", "name"}, {"id", "name"}, errors):
        if not isinstance(pub.get("id"), str) or not ID_RE.fullmatch(pub["id"]):
            errors.append("publisher.id must match ^[a-z][a-z0-9-]{2,63}$")
        if not _text(pub.get("name"), 120):
            errors.append("publisher.name must be 1-120 printable characters")
    if "description" in m and not _text(m["description"], 500):
        errors.append("description must be 1-500 printable characters")
    if "category" in m and not _text(m["category"], 80):
        errors.append("category must be 1-80 printable characters")
    if "license" in m and (not isinstance(m["license"], str) or not LICENSE_RE.fullmatch(m["license"])):
        errors.append("license must be an SPDX-style identifier")
    if "homepage" in m:
        h = m["homepage"]
        ok = False
        if isinstance(h, str) and len(h) <= 200 and h.isascii() and not any(c.isspace() or ord(c) < 32 for c in h):
            u = urlsplit(h)
            ok = u.scheme == "https" and bool(u.hostname) and u.username is None and u.password is None
        if not ok:
            errors.append("homepage must be an https URL without credentials")

    # execution
    mode = None
    ex = m.get("execution")
    if _keys(ex, "execution", {"mode", "runtime", "limits"}, {"mode"}, errors):
        mode = ex.get("mode")
        if mode not in EXECUTION_MODES:
            errors.append("execution.mode must be disabled, declarative or sandboxed")
        if mode == "sandboxed":
            if ex.get("runtime") not in RUNTIMES:
                errors.append(f"execution.runtime must be one of {sorted(RUNTIMES)} for sandboxed plugins")
            if "entrypoint" not in m:
                errors.append("sandboxed plugins require an entrypoint")
            lim = ex.get("limits")
            if lim is None:
                errors.append("sandboxed plugins must declare execution.limits")
            elif _keys(lim, "execution.limits", set(EXEC_LIMIT_MAX), set(EXEC_LIMIT_MAX), errors):
                for k, mx in EXEC_LIMIT_MAX.items():
                    if not _is_int(lim.get(k)) or not 1 <= lim[k] <= mx:
                        errors.append(f"execution.limits.{k} must be an integer in 1..{mx}")
        else:
            if "runtime" in ex or "limits" in ex:
                errors.append("runtime/limits are only valid for sandboxed plugins")
            if "entrypoint" in m:
                errors.append("entrypoint is only valid for sandboxed plugins")
    if "entrypoint" in m:
        e = m["entrypoint"]
        if (not isinstance(e, str) or not ENTRYPOINT_RE.fullmatch(e) or ".." in e.split("/")
                or "//" in e or e.endswith("/")):
            errors.append("entrypoint must be a safe relative path inside files/")

    # capabilities and permissions
    caps = m.get("capabilities")
    capset: set[str] = set()
    if (not isinstance(caps, list) or len(caps) > 16 or any(not isinstance(c, str) for c in caps)
            or any(c not in CAPABILITIES for c in caps if isinstance(c, str))
            or len(set(c for c in caps if isinstance(c, str))) != len(caps)):
        errors.append("capabilities must be at most 16 unique supported capability strings")
    else:
        capset = set(caps)
    perm_names = _validate_permissions(m.get("permissions"), errors)
    for c in sorted(capset):
        need = CAPABILITY_PERMISSION.get(c)
        if need and need not in perm_names:
            errors.append(f"capability {c} requires permission {need} to be declared")
    if mode == "disabled" and (capset or perm_names):
        errors.append("execution.mode 'disabled' must not declare capabilities or permissions")

    # config schema
    if "config_schema" in m:
        validate_schema_subset(m["config_schema"], "config_schema", errors, allow_secret=True)

    # dependencies
    deps = m.get("dependencies", [])
    if not isinstance(deps, list) or len(deps) > 16:
        errors.append("dependencies must be a list of at most 16 entries")
    else:
        seen = set()
        for i, d in enumerate(deps):
            p = f"dependencies[{i}]"
            if not _keys(d, p, {"id", "range"}, {"id", "range"}, errors):
                continue
            if not isinstance(d.get("id"), str) or not ID_RE.fullmatch(d["id"]):
                errors.append(f"{p}.id invalid")
            elif d["id"] == pid:
                errors.append(f"{p}.id must not reference the plugin itself")
            elif d["id"] in seen:
                errors.append(f"{p}.id duplicates an earlier dependency")
            else:
                seen.add(d["id"])
            r = d.get("range")
            parts = r.split(",") if isinstance(r, str) and r else []
            if not 1 <= len(parts) <= 4 or any(not RANGE_RE.fullmatch(x) for x in parts):
                errors.append(f"{p}.range must be 1-4 comma-separated comparators like '>=1.0.0,<2.0.0'")

    # tools
    tools = m.get("tools", [])
    if not isinstance(tools, list) or len(tools) > 32:
        errors.append("tools must be a list of at most 32 entries")
    else:
        names = set()
        if tools and "tool_provider" not in capset:
            errors.append("declaring tools requires the tool_provider capability")
        for i, t in enumerate(tools):
            p = f"tools[{i}]"
            if not _keys(t, p, {"name", "description", "input_schema", "output_schema", "permissions",
                                "requires_approval"},
                         {"name", "description", "input_schema", "output_schema", "permissions",
                          "requires_approval"}, errors):
                continue
            if not isinstance(t.get("name"), str) or not IDENT_RE.fullmatch(t["name"]):
                errors.append(f"{p}.name invalid")
            elif t["name"] in names:
                errors.append(f"{p}.name duplicates an earlier tool")
            else:
                names.add(t["name"])
            if not _text(t.get("description"), 300):
                errors.append(f"{p}.description invalid")
            validate_schema_subset(t.get("input_schema"), f"{p}.input_schema", errors)
            validate_schema_subset(t.get("output_schema"), f"{p}.output_schema", errors)
            tp = t.get("permissions")
            if (not isinstance(tp, list) or len(tp) > 8 or any(not isinstance(x, str) for x in tp)
                    or len(set(tp)) != len(tp)):
                errors.append(f"{p}.permissions must be a list of unique permission names")
            else:
                if not set(tp) <= perm_names:
                    errors.append(f"{p}.permissions must be a subset of the manifest permissions")
                if not isinstance(t.get("requires_approval"), bool):
                    errors.append(f"{p}.requires_approval must be boolean")
                elif set(tp) & SIDE_EFFECT_PERMISSIONS and not t["requires_approval"]:
                    errors.append(f"{p}: tools with side-effect permissions must set requires_approval=true")

    # events
    events = m.get("events", [])
    if (not isinstance(events, list) or len(events) > 16
            or any(not isinstance(e, str) or not EVENT_RE.fullmatch(e) for e in events)
            or len(set(e for e in events if isinstance(e, str))) != len(events)):
        errors.append("events must be at most 16 unique dotted lowercase event names")
    elif events and "event_subscriber" not in capset:
        errors.append("declaring events requires the event_subscriber capability")

    # compatibility
    comp = m.get("compatibility")
    if _keys(comp, "compatibility", {"platform_api", "min_platform_version"}, {"platform_api"}, errors):
        if comp.get("platform_api") != "v1":
            errors.append("compatibility.platform_api must be 'v1'")
        if "min_platform_version" in comp:
            mv = comp["min_platform_version"]
            if not isinstance(mv, str) or not SEMVER_RE.fullmatch(mv):
                errors.append("compatibility.min_platform_version must be a semantic version")


def parse_manifest_bytes(data: bytes) -> dict:
    """Parse manifest.json bytes strictly. Raises ManifestError."""
    try:
        obj = strict_json_loads(data, max_bytes=MAX_MANIFEST_BYTES, what="manifest")
    except ValueError as exc:
        raise ManifestError(str(exc)) from None
    if not isinstance(obj, dict):
        raise ManifestError("manifest must be a JSON object")
    return obj


def validate_any(m: Any) -> tuple[int, list[str]]:
    """Dispatch on ``schema_version``: absent -> legacy v1, 2 -> strict v2."""
    if isinstance(m, dict) and "schema_version" in m:
        return SCHEMA_VERSION, validate_manifest_v2(m)
    return 1, validate_manifest_v1(m)


def is_platform_compatible(m: dict, platform_version: str) -> bool:
    """True when ``platform_version`` satisfies ``compatibility.min_platform_version``."""
    mv = m.get("compatibility", {}).get("min_platform_version")
    if mv is None:
        return True
    if not SEMVER_RE.fullmatch(platform_version):
        return False
    return _version_tuple(platform_version) >= _version_tuple(mv)


def summarize(m: dict) -> dict:
    """Schema-independent summary for catalogues/UI (never trusts unvalidated data)."""
    pub = m.get("publisher")
    return {
        "schema_version": m.get("schema_version", 1),
        "id": m.get("id"), "name": m.get("name"), "version": m.get("version"),
        "publisher": pub.get("name") if isinstance(pub, dict) else pub,
        "execution_mode": (m.get("execution", {}).get("mode") if isinstance(m.get("execution"), dict)
                           else m.get("execution")),
    }
