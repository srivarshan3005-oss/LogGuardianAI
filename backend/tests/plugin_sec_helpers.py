"""Shared helpers for the plugin security foundation tests (stdlib only)."""
import copy
import io
import json
import os
import stat
import struct
import zipfile
from datetime import timedelta

from app.plugins.archive import write_archive, read_archive
from app.plugins.canonical import canonical_json, utcnow
from app.plugins.integrity import build_integrity
from app.plugins.package import build_package, sign_package
from app.plugins.revocation import create_revocation_document, verify_revocation_document
from app.plugins.signing import generate_private_key, raw_public_bytes, key_id_for_raw
from app.plugins.trust import TrustStore, TrustedKey


def manifest(**over):
    m = {
        "schema_version": 2, "id": "demo-plugin", "name": "Demo Plugin", "version": "1.2.3",
        "publisher": {"id": "acme-corp", "name": "Acme Corp"},
        "description": "Reads logs for the demo.",
        "execution": {"mode": "declarative"},
        "capabilities": ["read_logs"],
        "permissions": [{"name": "logs:read", "reason": "Read logs to summarise them"}],
        "compatibility": {"platform_api": "v1"},
    }
    m.update(over)
    return m


def write_source(root, m=None, files=None):
    os.makedirs(os.path.join(root, "files"), exist_ok=True)
    with open(os.path.join(root, "manifest.json"), "w") as fh:
        json.dump(m if m is not None else manifest(), fh)
    for name, content in (files if files is not None else {"README.md": b"hello"}).items():
        p = os.path.join(root, "files", name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(content)
    return root


class Keys:
    """A publisher key, a revocation-authority key and a matching trust store."""

    def __init__(self, publisher_id="acme-corp"):
        self.pub_priv = generate_private_key()
        self.rev_priv = generate_private_key()
        self.pub_id = key_id_for_raw(raw_public_bytes(self.pub_priv.public_key()))
        self.rev_id = key_id_for_raw(raw_public_bytes(self.rev_priv.public_key()))
        self.trust = TrustStore()
        self.trust.add_publisher_key(publisher_id, "Acme Corp",
                                     TrustedKey(self.pub_id, raw_public_bytes(self.pub_priv.public_key())))
        self.trust.add_revocation_authority(TrustedKey(self.rev_id, raw_public_bytes(self.rev_priv.public_key())))

    def revocations(self, **kw):
        kw.setdefault("sequence", 1)
        doc = create_revocation_document(self.rev_priv, **kw)
        return verify_revocation_document(canonical_json(doc), self.trust)


def signed_package(tmp, keys, m=None, files=None, name="src"):
    src = write_source(os.path.join(tmp, name), m, files)
    return sign_package(build_package(src), keys.pub_priv)


def unsigned_package(tmp, m=None, files=None, name="src"):
    return build_package(write_source(os.path.join(tmp, name), m, files))


def entries_of(pkg):
    return read_archive(pkg)


def rebuild(entries):
    return write_archive(entries)


def refresh_integrity(entries):
    entries = dict(entries)
    entries.pop("SIGNATURE.json", None) if False else None
    entries["INTEGRITY.json"] = canonical_json(build_integrity(entries))
    return entries


def raw_zip(items, comment=b""):
    """Write a ZIP with arbitrary names/attrs, bypassing all of our safety checks.
    items: list of (name, bytes, extra_attr_dict)"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in items:
            name, data = item[0], item[1]
            opts = item[2] if len(item) > 2 else {}
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = opts.get("compress_type", zipfile.ZIP_DEFLATED)
            zi.external_attr = opts.get("external_attr", (stat.S_IFREG | 0o644) << 16)
            zf.writestr(zi, data)
        zf.comment = comment
    return buf.getvalue()


def patch_flag_encrypted(data):
    out = bytearray(data)
    i = 0
    while (i := out.find(b"PK\x03\x04", i)) != -1:
        out[i + 6] |= 1
        i += 4
    i = 0
    while (i := out.find(b"PK\x01\x02", i)) != -1:
        out[i + 8] |= 1
        i += 4
    return bytes(out)


def patch_central_size(data, new_size):
    """Make every central-directory record lie about the uncompressed size."""
    out = bytearray(data)
    i = 0
    while (i := out.find(b"PK\x01\x02", i)) != -1:
        out[i + 24:i + 28] = struct.pack("<I", new_size)
        i += 4
    return bytes(out)
