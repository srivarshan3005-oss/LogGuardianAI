"""``lgplugin`` - plugin builder / signer / verifier CLI.

Run as ``python -m app.plugins.cli <command>`` from the ``backend`` directory.

Exit codes: 0 success, 1 rejected/verification failed, 2 usage or I/O error.
Passphrases are read from ``--passphrase-file`` or the ``LOGGUARDIAN_KEY_PASSPHRASE``
environment variable, never from command-line arguments.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .canonical import canonical_json, strict_json_loads, utcnow
from .errors import PluginSecurityError
from .manifest_v2 import validate_any
from .package import build_package, inspect_package, sign_package, verify_package
from .revocation import (MAX_LIST_BYTES, create_revocation_document, load_revocations, verify_revocation_document)
from .signing import (generate_private_key, load_private_key, parse_public_key_doc, public_key_doc,
                      serialize_private_key, write_new_private_key)
from .trust import TrustStore, TrustedKey

PASS_ENV = "LOGGUARDIAN_KEY_PASSPHRASE"
MAX_INPUT = 12 * 1024 * 1024


class UsageError(Exception):
    pass


def _read(path: str, limit: int = MAX_INPUT) -> bytes:
    try:
        with open(path, "rb") as fh:
            data = fh.read(limit + 1)
    except OSError as exc:
        raise UsageError(f"cannot read {path}: {exc.strerror}") from None
    if len(data) > limit:
        raise UsageError(f"{path} is too large")
    return data


def _write_new(path: str, data: bytes) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except FileExistsError:
        raise UsageError(f"refusing to overwrite existing file: {path}") from None
    except OSError as exc:
        raise UsageError(f"cannot write {path}: {exc.strerror}") from None


def _passphrase(args) -> bytes | None:
    if getattr(args, "passphrase_file", None):
        return _read(args.passphrase_file, 4096).rstrip(b"\r\n")
    env = os.environ.get(PASS_ENV)
    return env.encode() if env else None


def _out(args, obj) -> None:
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2, sort_keys=True))
    else:
        for k, v in obj.items():
            print(f"{k}: {v}")


def _load_priv(args):
    return load_private_key(_read(args.key, 8192), _passphrase(args))


TEMPLATE = {
    "schema_version": 2, "id": "my-plugin", "name": "My Plugin", "version": "0.1.0",
    "publisher": {"id": "my-publisher", "name": "My Publisher"},
    "description": "Describe what this plugin provides.",
    "execution": {"mode": "disabled"}, "capabilities": [], "permissions": [],
    "compatibility": {"platform_api": "v1"},
}


def cmd_init(a):
    d = a.directory
    os.makedirs(os.path.join(d, "files"), exist_ok=False)
    m = dict(TEMPLATE, id=a.id, name=a.name or a.id, publisher={"id": a.publisher_id, "name": a.publisher_name or a.publisher_id})
    errs = validate_any(m)[1]
    if errs:
        raise UsageError("; ".join(errs))
    _write_new(os.path.join(d, "manifest.json"), (json.dumps(m, indent=2) + "\n").encode())
    _write_new(os.path.join(d, "files", "README.md"), f"# {m['name']}\n".encode())
    _out(a, {"created": d, "next": "edit manifest.json, then: validate, build, sign, verify"})
    return 0


def cmd_validate(a):
    path = os.path.join(a.path, "manifest.json") if os.path.isdir(a.path) else a.path
    try:
        m = strict_json_loads(_read(path, 65536), max_bytes=65536, what="manifest")
    except ValueError as exc:
        _out(a, {"valid": False, "errors": [str(exc)]})
        return 1
    ver, errs = validate_any(m)
    _out(a, {"schema_version": ver, "valid": not errs, "errors": errs})
    return 0 if not errs else 1


def cmd_keygen(a):
    pw = _passphrase(a)
    if pw is None and not a.no_passphrase:
        raise UsageError(f"set {PASS_ENV} or --passphrase-file (>=12 chars), or pass --no-passphrase explicitly")
    priv = generate_private_key()
    base = os.path.join(a.out_dir, a.name)
    os.makedirs(a.out_dir, exist_ok=True)
    write_new_private_key(base + ".private.pem", serialize_private_key(priv, pw))
    pub = public_key_doc(priv.public_key())
    _write_new(base + ".public.json", (json.dumps(pub, indent=2) + "\n").encode())
    _out(a, {"key_id": pub["key_id"], "private_key": base + ".private.pem (mode 0600; back it up offline, never commit or package it)",
             "public_key": base + ".public.json", "encrypted": pw is not None})
    return 0


def cmd_build(a):
    data = build_package(a.directory)
    _write_new(a.output, data)
    _out(a, {"package": a.output, "bytes": len(data), "signed": False})
    return 0


def cmd_sign(a):
    data = sign_package(_read(a.package), _load_priv(a))
    _write_new(a.output, data)
    _out(a, {"package": a.output, "bytes": len(data), "signed": True,
             "note": "signed; run verify against your trust store to confirm"})
    return 0


def cmd_inspect(a):
    _out(a, inspect_package(_read(a.package)))
    return 0


def cmd_verify(a):
    trust = TrustStore.load(a.trust)
    if a.revocations:
        rl = load_revocations(a.revocations, trust, state_path=a.revocation_state)
    elif a.no_revocation_check:
        rl = None
        print("WARNING: revocation check skipped", file=sys.stderr)
    else:
        raise UsageError("--revocations is required (or --no-revocation-check for offline development)")
    res = verify_package(_read(a.package), trust, rl, skip_revocation_check=rl is None,
                         platform_version=a.platform_version)
    _out(a, res.to_dict())
    return 0


def cmd_trust_add(a):
    pubdoc = strict_json_loads(_read(a.public_key, 4096), max_bytes=4096, what="public key")
    kid, raw = parse_public_key_doc(pubdoc)
    ts = TrustStore.load(a.trust) if os.path.exists(a.trust) else TrustStore()
    key = TrustedKey(kid, raw, "active")
    if a.revocation_authority:
        ts.add_revocation_authority(key)
    else:
        if not a.publisher_id or not a.publisher_name:
            raise UsageError("--publisher-id and --publisher-name are required")
        ts.add_publisher_key(a.publisher_id, a.publisher_name, key)
    ts.save(a.trust)
    _out(a, {"trusted_key": kid, "role": "revocation-authority" if a.revocation_authority else f"publisher:{a.publisher_id}"})
    return 0


def cmd_trust_retire(a):
    ts = TrustStore.load(a.trust)
    ts.retire_key(a.publisher_id, a.key_id)
    ts.save(a.trust)
    _out(a, {"retired": a.key_id})
    return 0


def cmd_revocation_create(a):
    priv = _load_priv(a)
    pkgs = []
    for p in a.revoke_package or []:
        if "@" not in p:
            raise UsageError("--revoke-package must look like plugin-id@1.2.3")
        pkgs.append(tuple(p.split("@", 1)))
    doc = create_revocation_document(priv, sequence=a.sequence, valid_days=a.valid_days,
                                     revoked_keys=a.revoke_key or [], revoked_publishers=a.revoke_publisher or [],
                                     revoked_packages=pkgs, revoked_digests=a.revoke_digest or [],
                                     reason_default=a.reason)
    _write_new(a.output, canonical_json(doc) + b"\n")
    _out(a, {"revocation_list": a.output, "sequence": a.sequence})
    return 0


def cmd_revocation_verify(a):
    trust = TrustStore.load(a.trust)
    rl = verify_revocation_document(_read(a.file, MAX_LIST_BYTES), trust)
    _out(a, {"valid": True, "sequence": rl.sequence, "expires_at": rl.expires_at.isoformat(),
             "revoked_keys": len(rl.keys), "revoked_publishers": len(rl.publishers),
             "revoked_packages": len(rl.packages), "revoked_digests": len(rl.digests)})
    return 0




def cmd_agent_test(a):
    """Offline contract harness: validate one tool input against a v2 manifest; never executes plugin code."""
    from .runtime.protocol import validate_against_schema, ProtocolError
    manifest_path = os.path.join(a.manifest, "manifest.json") if os.path.isdir(a.manifest) else a.manifest
    try:
        manifest = strict_json_loads(_read(manifest_path, 65536), max_bytes=65536, what="manifest")
        sample = strict_json_loads(_read(a.input, 8192), max_bytes=8192, what="tool input")
    except ValueError as exc:
        _out(a, {"valid": False, "errors": [str(exc)]})
        return 1
    version, errors = validate_any(manifest)
    if errors:
        _out(a, {"valid": False, "schema_version": version, "errors": errors})
        return 1
    tool = next((t for t in manifest.get("tools", []) if t.get("name") == a.tool), None)
    if tool is None:
        _out(a, {"valid": False, "errors": ["tool not found in manifest"]})
        return 1
    try:
        validate_against_schema(tool["input_schema"], sample, "input")
    except ProtocolError as exc:
        _out(a, {"valid": False, "tool": a.tool, "errors": [str(exc)]})
        return 1
    _out(a, {"valid": True, "tool": a.tool, "input_bytes": len(canonical_json(sample)),
             "execution": "not performed; offline contract validation only"})
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lgplugin", description=__doc__.split("\n")[0])
    p.add_argument("--json", action="store_true", help="machine-readable output")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        sp.set_defaults(fn=fn)
        return sp
    s = add("init", cmd_init, "create a plugin skeleton"); s.add_argument("directory"); s.add_argument("--id", required=True)
    s.add_argument("--name"); s.add_argument("--publisher-id", required=True); s.add_argument("--publisher-name")
    s = add("validate", cmd_validate, "validate a manifest (v1 or v2)"); s.add_argument("path")
    s = add("lint-v2", cmd_validate, "strictly lint a schema v2 manifest"); s.add_argument("path")
    s = add("agent-test", cmd_agent_test, "offline local tool input contract harness (no plugin code execution)")
    s.add_argument("manifest"); s.add_argument("tool"); s.add_argument("input")
    s = add("keygen", cmd_keygen, "generate an Ed25519 key pair"); s.add_argument("--out-dir", required=True)
    s.add_argument("--name", required=True); s.add_argument("--passphrase-file"); s.add_argument("--no-passphrase", action="store_true")
    s = add("build", cmd_build, "build an unsigned package"); s.add_argument("directory"); s.add_argument("-o", "--output", required=True)
    s = add("sign", cmd_sign, "sign a package"); s.add_argument("package"); s.add_argument("--key", required=True)
    s.add_argument("--passphrase-file"); s.add_argument("-o", "--output", required=True)
    s = add("inspect", cmd_inspect, "integrity-only inspection (no signature/trust check)"); s.add_argument("package")
    s = add("verify", cmd_verify, "full verification: integrity, signature, trust, revocation"); s.add_argument("package")
    s.add_argument("--trust", required=True); s.add_argument("--revocations"); s.add_argument("--revocation-state")
    s.add_argument("--no-revocation-check", action="store_true"); s.add_argument("--platform-version")
    s = add("trust-add", cmd_trust_add, "add a public key to the trust store"); s.add_argument("--trust", required=True)
    s.add_argument("--public-key", required=True); s.add_argument("--publisher-id"); s.add_argument("--publisher-name")
    s.add_argument("--revocation-authority", action="store_true")
    s = add("trust-retire", cmd_trust_retire, "mark a publisher key retired (rotation)"); s.add_argument("--trust", required=True)
    s.add_argument("--publisher-id", required=True); s.add_argument("--key-id", required=True)
    s = add("revocation-create", cmd_revocation_create, "create and sign a revocation list")
    s.add_argument("--key", required=True); s.add_argument("--passphrase-file"); s.add_argument("--sequence", type=int, required=True)
    s.add_argument("--valid-days", type=int, default=30); s.add_argument("--reason", default="revoked")
    s.add_argument("--revoke-key", action="append"); s.add_argument("--revoke-publisher", action="append")
    s.add_argument("--revoke-package", action="append", help="plugin-id@version"); s.add_argument("--revoke-digest", action="append")
    s.add_argument("-o", "--output", required=True)
    s = add("revocation-verify", cmd_revocation_verify, "verify a revocation list"); s.add_argument("file"); s.add_argument("--trust", required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except PluginSecurityError as exc:
        print(f"REJECTED [{exc.code}]: {exc}", file=sys.stderr)
        return 1
    except (UsageError, FileExistsError, FileNotFoundError, NotADirectoryError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
