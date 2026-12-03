"""Build, sign and verify plugin packages (``.lgpkg`` ZIP archives).

Layout::

    manifest.json     strict v2 manifest
    files/...         payload (declarative resources / source; never executed by this module)
    INTEGRITY.json    SHA-256 + size for manifest.json and every files/ entry
    SIGNATURE.json    Ed25519 signature binding publisher, plugin id/version and the integrity digest

Verification order (any failure rejects the package): archive safety -> integrity ->
manifest v2 -> layout (entrypoint exists, no embedded private keys) -> signature document
-> publisher/key trust -> Ed25519 signature -> revocation (key, publisher, package, digest).

A successful verification never enables execution: ``execution_enabled`` is always False
because no isolated runtime exists in this release.
"""
from __future__ import annotations

import os
import re
import stat
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .archive import DEFAULT_LIMITS, PAYLOAD_PREFIX, ArchiveLimits, read_archive, validate_entry_name, write_archive
from .canonical import canonical_json, format_time, parse_time, strict_json_loads, utcnow
from .errors import (ArchiveError, IntegrityError, ManifestError, RevokedError, SignatureError, TrustError)
from .integrity import build_integrity, integrity_digest, verify_integrity
from .manifest_v2 import is_platform_compatible, parse_manifest_bytes, summarize, validate_manifest_v2
from .revocation import RevocationList
from .signing import DOMAIN_PACKAGE, key_id_for_raw, raw_public_bytes, sign_document, verify_document
from .trust import TrustStore

from datetime import timedelta
SIGNATURE_SKEW = timedelta(minutes=5)
MAX_SIGNATURE_BYTES = 8 * 1024
_PRIVATE_KEY_MARKER = re.compile(rb"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----")
_FORBIDDEN_BASENAMES = re.compile(r"^(id_(rsa|dsa|ecdsa|ed25519)|.*\.(pem|key|p12|pfx|jks|keystore))$", re.I)


def scan_for_secrets(entries: dict[str, bytes]) -> None:
    """Reject packages that ship private key material (accidental key leakage)."""
    for name, blob in entries.items():
        base = name.rsplit("/", 1)[-1]
        if _FORBIDDEN_BASENAMES.match(base):
            raise ArchiveError(f"file name suggests key material, refusing: {name!r}")
        if _PRIVATE_KEY_MARKER.search(blob):
            raise ArchiveError(f"private key material found in {name!r}; never ship signing keys")


@dataclass
class VerificationResult:
    plugin_id: str
    version: str
    publisher_id: str
    publisher_name: str
    key_id: str
    package_sha256: str
    schema_version: int = 2
    integrity_verified: bool = True
    signature_verified: bool = True
    publisher_trusted: bool = True
    revocation_checked: bool = True
    file_count: int = 0
    warnings: list = field(default_factory=list)
    execution_enabled: bool = False
    runtime_note: str = "Verification never enables execution. Execution is a separate step that additionally requires the runtime isolation self-test to pass (see PLUGIN_RUNTIME_ARCHITECTURE.md)."

    def to_dict(self) -> dict:
        return asdict(self)


def _validated_manifest(entries: dict[str, bytes]) -> dict:
    if "manifest.json" not in entries:
        raise ManifestError("package has no manifest.json")
    m = parse_manifest_bytes(entries["manifest.json"])
    if "schema_version" not in m:
        raise ManifestError("packages require a schema_version 2 manifest; legacy v1 manifests are catalogue-only")
    errs = validate_manifest_v2(m)
    if errs:
        raise ManifestError("invalid manifest: " + "; ".join(errs[:8]))
    ep = m.get("entrypoint")
    if ep is not None and PAYLOAD_PREFIX + ep not in entries:
        raise ManifestError("entrypoint does not exist in the package payload")
    return m


# --------------------------------------------------------------------- build
def collect_directory(src_dir: str, limits: ArchiveLimits = DEFAULT_LIMITS) -> dict[str, bytes]:
    """Read ``manifest.json`` and ``files/**`` from a source directory without following symlinks."""
    entries: dict[str, bytes] = {}
    total = 0

    def read_regular(path: str, arc: str) -> None:
        nonlocal total
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            raise ArchiveError(f"only regular files may be packaged (symlink/special file: {arc!r})")
        if st.st_size > limits.max_file_bytes:
            raise ArchiveError(f"file too large: {arc!r}")
        total += st.st_size
        if total > limits.max_total_bytes:
            raise ArchiveError("source tree exceeds total size limit")
        with open(path, "rb") as fh:
            entries[arc] = fh.read()

    root = os.path.abspath(src_dir)
    mpath = os.path.join(root, "manifest.json")
    if not os.path.lexists(mpath):
        raise ManifestError("source directory has no manifest.json")
    read_regular(mpath, "manifest.json")
    fdir = os.path.join(root, "files")
    if os.path.lexists(fdir):
        if not stat.S_ISDIR(os.lstat(fdir).st_mode):
            raise ArchiveError("'files' must be a real directory")
        for cur, dirs, names in os.walk(fdir, followlinks=False):
            for d in list(dirs):
                if stat.S_ISLNK(os.lstat(os.path.join(cur, d)).st_mode):
                    raise ArchiveError(f"symlinked directory not allowed: {d!r}")
            for n in names:
                full = os.path.join(cur, n)
                arc = os.path.relpath(full, root).replace(os.sep, "/")
                validate_entry_name(arc, limits)
                read_regular(full, arc)
                if len(entries) > limits.max_entries - 2:
                    raise ArchiveError("too many files")
    return entries


def build_package(src_dir: str, limits: ArchiveLimits = DEFAULT_LIMITS) -> bytes:
    """Build an **unsigned** package from a source directory (manifest validated, secrets refused)."""
    entries = collect_directory(src_dir, limits)
    _validated_manifest(entries)
    scan_for_secrets(entries)
    entries["INTEGRITY.json"] = canonical_json(build_integrity(entries))
    return write_archive(entries, limits)


# --------------------------------------------------------------------- sign
def sign_package(package: bytes, priv: Ed25519PrivateKey, *, signed_at: datetime | None = None,
                 limits: ArchiveLimits = DEFAULT_LIMITS) -> bytes:
    """Add (or replace) SIGNATURE.json. The package is fully re-validated first."""
    entries = read_archive(package, limits)
    entries.pop("SIGNATURE.json", None)
    manifest = _validated_manifest(entries)
    scan_for_secrets(entries)
    integrity = verify_integrity(entries)
    doc = {
        "schema": 1, "algorithm": "ed25519",
        "key_id": key_id_for_raw(raw_public_bytes(priv.public_key())),
        "publisher_id": manifest["publisher"]["id"],
        "plugin_id": manifest["id"], "plugin_version": manifest["version"],
        "signed_at": format_time(signed_at or utcnow()),
        "integrity_sha256": integrity_digest(integrity),
    }
    signed = dict(doc, signature=sign_document(priv, DOMAIN_PACKAGE, doc))
    entries["SIGNATURE.json"] = canonical_json(signed)
    return write_archive(entries, limits)


# ------------------------------------------------------------------- verify
def inspect_package(package: bytes, limits: ArchiveLimits = DEFAULT_LIMITS) -> dict:
    """Integrity-only inspection. **Does not verify any signature or trust** and says so."""
    entries = read_archive(package, limits)
    manifest = _validated_manifest(entries)
    integrity = verify_integrity(entries)
    return {"manifest": summarize(manifest), "integrity_verified": True,
            "package_sha256": integrity_digest(integrity), "signature_present": "SIGNATURE.json" in entries,
            "signature_verified": False, "publisher_trusted": False,
            "note": "inspect does not check signatures, publisher trust or revocation; use verify",
            "files": sorted(integrity["files"])}


def verify_package(package: bytes, trust: TrustStore, revocations: RevocationList | None, *,
                   now: datetime | None = None, limits: ArchiveLimits = DEFAULT_LIMITS,
                   platform_version: str | None = None,
                   skip_revocation_check: bool = False) -> VerificationResult:
    """Fully verify a package or raise a :class:`PluginSecurityError` subclass.

    ``revocations`` is mandatory unless ``skip_revocation_check=True`` is passed
    explicitly (the result then reports ``revocation_checked=False``).
    """
    now = now or utcnow()
    if revocations is None and not skip_revocation_check:
        raise RevokedError("a verified revocation list is required (pass skip_revocation_check=True only for offline development)")
    entries = read_archive(package, limits)
    manifest = _validated_manifest(entries)
    scan_for_secrets(entries)
    integrity = verify_integrity(entries)
    digest = integrity_digest(integrity)
    if platform_version is not None and not is_platform_compatible(manifest, platform_version):
        raise ManifestError("plugin requires a newer platform version")

    raw_sig = entries.get("SIGNATURE.json")
    if raw_sig is None:
        raise SignatureError("package is unsigned")
    try:
        sig = strict_json_loads(raw_sig, max_bytes=MAX_SIGNATURE_BYTES, what="SIGNATURE.json")
    except ValueError as exc:
        raise SignatureError(str(exc)) from None
    expected = {"schema", "algorithm", "key_id", "publisher_id", "plugin_id", "plugin_version",
               "signed_at", "integrity_sha256", "signature"}
    if not isinstance(sig, dict) or set(sig) != expected or sig["schema"] != 1 or sig["algorithm"] != "ed25519":
        raise SignatureError("malformed SIGNATURE.json")
    if raw_sig != canonical_json(sig):
        raise SignatureError("SIGNATURE.json is not in canonical form")
    pub = manifest["publisher"]
    for sk, mv in (("publisher_id", pub["id"]), ("plugin_id", manifest["id"]),
                   ("plugin_version", manifest["version"]), ("integrity_sha256", digest)):
        if sig[sk] != mv:
            raise SignatureError(f"signature does not match package ({sk})")
    try:
        signed_at = parse_time(sig["signed_at"])
    except ValueError as exc:
        raise SignatureError(str(exc)) from None
    if signed_at > now + SIGNATURE_SKEW:
        raise SignatureError("signature timestamp is in the future")
    if not isinstance(sig["key_id"], str):
        raise SignatureError("malformed key_id")

    key, warnings = trust.publisher_key(pub["id"], sig["key_id"], now)   # raises TrustError
    body = {k: v for k, v in sig.items() if k != "signature"}
    if not verify_document(key.public_raw, DOMAIN_PACKAGE, body, sig["signature"]):
        raise SignatureError("signature verification failed (package or signature was tampered with)")

    if revocations is not None:
        for what, reason in (("signing key", revocations.key_revoked(key.key_id)),
                             ("publisher", revocations.publisher_revoked(pub["id"])),
                             ("package", revocations.package_revoked(manifest["id"], manifest["version"], digest))):
            if reason:
                raise RevokedError(f"{what} has been revoked: {reason}")
    else:
        warnings.append("revocation check was skipped")

    return VerificationResult(
        plugin_id=manifest["id"], version=manifest["version"], publisher_id=pub["id"],
        publisher_name=trust.publishers[pub["id"]]["name"], key_id=key.key_id, package_sha256=digest,
        revocation_checked=revocations is not None, file_count=len(integrity["files"]), warnings=warnings)
