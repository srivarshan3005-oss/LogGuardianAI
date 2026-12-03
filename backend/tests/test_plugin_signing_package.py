"""Ed25519 signing, package verification, trust, key rotation and attack scenarios."""
import os
import stat
import sys
import tempfile
import unittest
from datetime import timedelta

from app.plugins.archive import read_archive, write_archive
from app.plugins.canonical import canonical_json, format_time, utcnow
from app.plugins.errors import (ArchiveError, IntegrityError, ManifestError, PluginSecurityError, RevokedError,
                                SignatureError, TrustError)
from app.plugins.integrity import build_integrity
from app.plugins.package import build_package, inspect_package, sign_package, verify_package
from app.plugins.signing import (DOMAIN_PACKAGE, DOMAIN_REVOCATION, generate_private_key, key_id_for_raw,
                                 load_private_key, parse_public_key_doc, public_key_doc, raw_public_bytes,
                                 serialize_private_key, sign_document, verify_document, write_new_private_key)
from app.plugins.trust import TrustStore, TrustedKey
from tests.plugin_sec_helpers import (Keys, entries_of, manifest, rebuild, signed_package, unsigned_package,
                                      write_source)


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(); self.tmp = self._t.name
        self.addCleanup(self._t.cleanup)
        self.keys = Keys()
        self.rev = self.keys.revocations()

    def verify(self, pkg, **kw):
        kw.setdefault("revocations", self.rev)
        return verify_package(pkg, self.keys.trust, **kw)


class KeyHandling(unittest.TestCase):
    def test_sign_verify_roundtrip_and_tamper(self):
        k = generate_private_key(); raw = raw_public_bytes(k.public_key())
        doc = {"a": 1, "b": "x"}
        sig = sign_document(k, DOMAIN_PACKAGE, doc)
        self.assertTrue(verify_document(raw, DOMAIN_PACKAGE, doc, sig))
        self.assertFalse(verify_document(raw, DOMAIN_PACKAGE, {"a": 2, "b": "x"}, sig))
        self.assertFalse(verify_document(raw, DOMAIN_PACKAGE, doc, sig[:-4] + "AAAA"))

    def test_domain_separation(self):
        k = generate_private_key(); raw = raw_public_bytes(k.public_key()); doc = {"a": 1}
        sig = sign_document(k, DOMAIN_REVOCATION, doc)
        self.assertFalse(verify_document(raw, DOMAIN_PACKAGE, doc, sig))

    def test_wrong_key_and_garbage_signatures(self):
        a, b = generate_private_key(), generate_private_key()
        sig = sign_document(a, DOMAIN_PACKAGE, {"x": 1})
        self.assertFalse(verify_document(raw_public_bytes(b.public_key()), DOMAIN_PACKAGE, {"x": 1}, sig))
        for bad in ("", "!!!", None, 5, "A" * 10, "A" * 200):
            self.assertFalse(verify_document(raw_public_bytes(a.public_key()), DOMAIN_PACKAGE, {"x": 1}, bad))

    def test_encrypted_private_key_roundtrip_and_wrong_passphrase(self):
        k = generate_private_key()
        pem = serialize_private_key(k, b"a very long passphrase")
        self.assertIn(b"ENCRYPTED PRIVATE KEY", pem)
        self.assertEqual(raw_public_bytes(load_private_key(pem, b"a very long passphrase").public_key()),
                         raw_public_bytes(k.public_key()))
        with self.assertRaises(SignatureError):
            load_private_key(pem, b"wrong passphrase!!")
        with self.assertRaises(SignatureError):
            load_private_key(pem, None)

    def test_short_passphrase_rejected(self):
        with self.assertRaises(SignatureError):
            serialize_private_key(generate_private_key(), b"short")

    def test_load_rejects_non_ed25519_and_garbage(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization as s
        pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption())
        with self.assertRaises(SignatureError):
            load_private_key(pem)
        with self.assertRaises(SignatureError):
            load_private_key(b"garbage")

    def test_private_key_file_is_exclusive_and_owner_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "k.pem")
            write_new_private_key(p, b"secret")
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                write_new_private_key(p, b"other")
            with open(p, "rb") as fh:
                self.assertEqual(fh.read(), b"secret")

    def test_public_key_doc_validation(self):
        k = generate_private_key(); doc = public_key_doc(k.public_key())
        kid, raw = parse_public_key_doc(doc)
        self.assertEqual(kid, key_id_for_raw(raw))
        for mut in ({"key_id": "0" * 64}, {"public_key": "AAAA"}, {"algorithm": "rsa"}, {"schema": 2}, {"extra": 1}):
            with self.assertRaises(SignatureError, msg=str(mut)):
                parse_public_key_doc(dict(doc, **mut))
        with self.assertRaises(SignatureError):
            parse_public_key_doc("nope")


class BuildAndVerify(Base):
    def test_happy_path(self):
        res = self.verify(signed_package(self.tmp, self.keys))
        self.assertEqual((res.plugin_id, res.version, res.publisher_id), ("demo-plugin", "1.2.3", "acme-corp"))
        self.assertTrue(res.integrity_verified and res.signature_verified and res.publisher_trusted and res.revocation_checked)
        self.assertEqual(res.key_id, self.keys.pub_id)
        self.assertEqual(res.warnings, [])

    def test_execution_is_never_enabled_by_verification(self):
        m = manifest(execution={"mode": "sandboxed", "runtime": "python3.12", "entrypoint_placeholder": 1}) 
        m = manifest(execution={"mode": "sandboxed", "runtime": "python3.12",
                                "limits": {"cpu_seconds": 5, "memory_mb": 64, "timeout_seconds": 5, "output_kb": 10}},
                     entrypoint="main.py")
        pkg = signed_package(self.tmp, self.keys, m=m, files={"main.py": b"print(1)"})
        res = self.verify(pkg)
        self.assertFalse(res.execution_enabled)
        self.assertIn("never enables execution", res.runtime_note)

    def test_build_is_reproducible(self):
        src = write_source(os.path.join(self.tmp, "s"))
        self.assertEqual(build_package(src), build_package(src))

    def test_signature_is_deterministic_per_timestamp_and_verifies_independently(self):
        src = write_source(os.path.join(self.tmp, "s"))
        t = utcnow()
        a = sign_package(build_package(src), self.keys.pub_priv, signed_at=t)
        b = sign_package(build_package(src), self.keys.pub_priv, signed_at=t)
        self.assertEqual(a, b)
        self.assertEqual(self.verify(a).package_sha256, self.verify(b).package_sha256)

    def test_resigning_replaces_signature(self):
        pkg = signed_package(self.tmp, self.keys)
        other = generate_private_key()
        self.keys.trust.add_publisher_key("acme-corp", "Acme Corp",
                                          TrustedKey(key_id_for_raw(raw_public_bytes(other.public_key())),
                                                     raw_public_bytes(other.public_key())))
        res = self.verify(sign_package(pkg, other))
        self.assertEqual(res.key_id, key_id_for_raw(raw_public_bytes(other.public_key())))

    def test_unsigned_package_rejected(self):
        with self.assertRaisesRegex(SignatureError, "unsigned"):
            self.verify(unsigned_package(self.tmp))

    def test_inspect_never_claims_verification(self):
        info = inspect_package(signed_package(self.tmp, self.keys))
        self.assertTrue(info["integrity_verified"])
        self.assertFalse(info["signature_verified"]); self.assertFalse(info["publisher_trusted"])
        self.assertTrue(info["signature_present"])

    def test_private_keys_never_in_package(self):
        pem = serialize_private_key(self.keys.pub_priv, None)
        pkg = signed_package(self.tmp, self.keys)
        for e in entries_of(pkg).values():
            self.assertNotIn(b"PRIVATE KEY", e)
        self.assertNotIn(pem, b"".join(entries_of(pkg).values()))

    def test_build_refuses_embedded_private_key(self):
        pem = serialize_private_key(generate_private_key(), None)
        with self.assertRaisesRegex(ArchiveError, "private key"):
            unsigned_package(self.tmp, files={"notes.txt": b"x\n" + pem})
        for name in ("id_rsa", "deploy.pem", "signing.key", "cert.p12"):
            with self.assertRaises(ArchiveError, msg=name):
                unsigned_package(os.path.join(self.tmp, name), files={name: b"x"})

    def test_build_refuses_symlinks_hidden_and_bad_manifest(self):
        src = write_source(os.path.join(self.tmp, "s1"))
        if os.name == "posix":
            os.symlink("/etc/passwd", os.path.join(src, "files", "link"))
            with self.assertRaises(ArchiveError):
                build_package(src)
            src2 = write_source(os.path.join(self.tmp, "s2"))
            os.symlink("/etc", os.path.join(src2, "files", "dirlink"))
            with self.assertRaises(ArchiveError):
                build_package(src2)
        with self.assertRaises(ArchiveError):
            unsigned_package(os.path.join(self.tmp, "s3"), files={".env": b"A=1"})
        with self.assertRaises(ManifestError):
            unsigned_package(os.path.join(self.tmp, "s4"), m=manifest(id="BAD"))
        with self.assertRaises(ManifestError):
            build_package(os.path.join(self.tmp, "does-not-exist"))

    def test_build_refuses_missing_entrypoint(self):
        m = manifest(execution={"mode": "sandboxed", "runtime": "python3.12",
                                "limits": {"cpu_seconds": 5, "memory_mb": 64, "timeout_seconds": 5, "output_kb": 10}},
                     entrypoint="main.py")
        with self.assertRaisesRegex(ManifestError, "entrypoint"):
            unsigned_package(self.tmp, m=m, files={"other.py": b"x"})

    def test_legacy_v1_manifest_not_packageable(self):
        v1 = {"id": "sample-log-reader", "name": "S", "version": "1.0.0", "publisher": "Local",
              "execution": "declarative", "capabilities": ["read_logs"], "permissions": ["read logs"]}
        with self.assertRaisesRegex(ManifestError, "schema_version 2"):
            unsigned_package(self.tmp, m=v1)

    def test_platform_version_gate(self):
        m = manifest(compatibility={"platform_api": "v1", "min_platform_version": "5.0.0"})
        pkg = signed_package(self.tmp, self.keys, m=m)
        self.assertTrue(self.verify(pkg, platform_version="5.0.0"))
        with self.assertRaisesRegex(ManifestError, "newer platform"):
            self.verify(pkg, platform_version="4.9.9")


class TamperingAttacks(Base):
    def setUp(self):
        super().setUp()
        self.pkg = signed_package(self.tmp, self.keys, files={"a.txt": b"hello", "b.txt": b"world"})
        self.ents = entries_of(self.pkg)

    def test_payload_modified_after_signing(self):
        e = dict(self.ents); e["files/a.txt"] = b"MALICIOUS"
        with self.assertRaises(IntegrityError):
            self.verify(rebuild(e))

    def test_payload_modified_and_integrity_recomputed_signature_still_catches(self):
        e = dict(self.ents); e["files/a.txt"] = b"MALICIOUS"
        e["INTEGRITY.json"] = canonical_json(build_integrity(e))
        with self.assertRaisesRegex(SignatureError, "integrity_sha256|does not match"):
            self.verify(rebuild(e))

    def test_file_added_with_integrity_recomputed(self):
        e = dict(self.ents); e["files/backdoor.py"] = b"x"
        e["INTEGRITY.json"] = canonical_json(build_integrity(e))
        with self.assertRaises(SignatureError):
            self.verify(rebuild(e))

    def test_manifest_swapped_to_different_version(self):
        e = dict(self.ents)
        e["manifest.json"] = canonical_json(manifest(version="9.9.9"))
        e["INTEGRITY.json"] = canonical_json(build_integrity(e))
        with self.assertRaises(SignatureError):
            self.verify(rebuild(e))

    def test_manifest_permissions_escalated(self):
        e = dict(self.ents)
        e["manifest.json"] = canonical_json(manifest(
            capabilities=["read_logs", "emit_webhook"],
            permissions=[{"name": "logs:read", "reason": "r"}, {"name": "webhook:emit", "reason": "r"}]))
        e["INTEGRITY.json"] = canonical_json(build_integrity(e))
        with self.assertRaises(SignatureError):
            self.verify(rebuild(e))

    def test_signature_bytes_flipped(self):
        import json
        e = dict(self.ents)
        sig = json.loads(e["SIGNATURE.json"])
        raw = bytearray(__import__("base64").b64decode(sig["signature"])); raw[0] ^= 1
        sig["signature"] = __import__("base64").b64encode(bytes(raw)).decode()
        e["SIGNATURE.json"] = canonical_json(sig)
        with self.assertRaisesRegex(SignatureError, "verification failed"):
            self.verify(rebuild(e))

    def test_signature_fields_altered(self):
        import json
        for field, value in (("signed_at", format_time(utcnow() - timedelta(days=1))),
                             ("key_id", "f" * 64)):
            e = dict(self.ents); sig = json.loads(e["SIGNATURE.json"]); sig[field] = value
            e["SIGNATURE.json"] = canonical_json(sig)
            with self.assertRaises((SignatureError, TrustError), msg=field):
                self.verify(rebuild(e))

    def test_signature_document_mismatches(self):
        import json
        for field, value in (("publisher_id", "evil-corp"), ("plugin_id", "other-plugin"),
                             ("plugin_version", "0.0.1"), ("integrity_sha256", "0" * 64)):
            e = dict(self.ents); sig = json.loads(e["SIGNATURE.json"]); sig[field] = value
            e["SIGNATURE.json"] = canonical_json(sig)
            with self.assertRaisesRegex(SignatureError, "does not match", msg=field):
                self.verify(rebuild(e))

    def test_malformed_signature_documents(self):
        import json
        good = json.loads(self.ents["SIGNATURE.json"])
        variants = [b"", b"{}", b"[]", b"junk", canonical_json(dict(good, algorithm="rsa")),
                    canonical_json(dict(good, schema=2)), canonical_json(dict(good, extra=1)),
                    canonical_json({k: v for k, v in good.items() if k != "signature"}),
                    json.dumps(good, indent=2).encode()]
        for raw in variants:
            e = dict(self.ents); e["SIGNATURE.json"] = raw
            with self.assertRaises(SignatureError, msg=raw[:30]):
                self.verify(rebuild(e))

    def test_signature_removed(self):
        e = dict(self.ents); del e["SIGNATURE.json"]
        with self.assertRaisesRegex(SignatureError, "unsigned"):
            self.verify(rebuild(e))

    def test_signature_from_other_package_replayed(self):
        other = signed_package(self.tmp, self.keys, files={"a.txt": b"different"}, name="other")
        e = dict(self.ents); e["SIGNATURE.json"] = entries_of(other)["SIGNATURE.json"]
        with self.assertRaises(SignatureError):
            self.verify(rebuild(e))

    def test_future_dated_signature(self):
        src = write_source(os.path.join(self.tmp, "f"))
        pkg = sign_package(build_package(src), self.keys.pub_priv, signed_at=utcnow() + timedelta(days=2))
        with self.assertRaisesRegex(SignatureError, "future"):
            self.verify(pkg)

    def test_every_single_byte_flip_is_rejected_or_content_identical(self):
        """Flip every byte of a signed package. A flip must either be rejected, or be in ZIP
        metadata that does not alter any authenticated content (entries byte-identical)."""
        small = signed_package(self.tmp, self.keys, files={"a.txt": b"hi"}, name="small")
        original = entries_of(small)
        baseline = self.verify(small).to_dict()
        rejected = harmless = 0
        for i in range(len(small)):
            b = bytearray(small); b[i] ^= 0x01
            try:
                res = self.verify(bytes(b))
            except PluginSecurityError:
                rejected += 1
                continue
            self.assertEqual(entries_of(bytes(b)), original, f"content changed undetected at offset {i}")
            self.assertEqual(res.to_dict(), baseline)
            harmless += 1
        self.assertGreater(rejected, harmless)       # the vast majority of the file is authenticated
        self.assertGreater(rejected, 100)


class TrustAndImpersonation(Base):
    def test_unknown_publisher(self):
        stranger = Keys(); stranger.trust.publishers.clear()
        m = manifest(publisher={"id": "stranger-co", "name": "S"})
        pkg = signed_package(self.tmp, stranger, m=m)
        with self.assertRaisesRegex(TrustError, "not in the trust store"):
            self.verify(pkg)

    def test_attacker_signs_with_own_key_claiming_trusted_publisher(self):
        attacker = Keys()
        pkg = signed_package(self.tmp, attacker)        # publisher acme-corp, attacker's key
        with self.assertRaisesRegex(TrustError, "not trusted for publisher"):
            self.verify(pkg)

    def test_key_trusted_for_other_publisher_cannot_sign_for_this_one(self):
        other = Keys("other-corp")
        self.keys.trust.add_publisher_key("other-corp", "Other", other.trust.publishers["other-corp"]["keys"][other.pub_id])
        pkg = signed_package(self.tmp, other)           # manifest says acme-corp, key belongs to other-corp
        with self.assertRaises(TrustError):
            self.verify(pkg)

    def test_one_key_cannot_belong_to_two_publishers(self):
        key = self.keys.trust.publishers["acme-corp"]["keys"][self.keys.pub_id]
        with self.assertRaisesRegex(TrustError, "different principal"):
            self.keys.trust.add_publisher_key("evil-corp", "Evil", key)

    def test_publisher_key_cannot_double_as_revocation_authority(self):
        key = self.keys.trust.publishers["acme-corp"]["keys"][self.keys.pub_id]
        with self.assertRaises(TrustError):
            self.keys.trust.add_revocation_authority(key)

    def test_key_validity_window(self):
        t = TrustStore(); k = self.keys.pub_priv
        now = utcnow()
        raw = raw_public_bytes(k.public_key()); kid = key_id_for_raw(raw)
        t.add_publisher_key("acme-corp", "Acme", TrustedKey(kid, raw, "active", now + timedelta(days=1), None))
        pkg = signed_package(self.tmp, self.keys)
        with self.assertRaisesRegex(TrustError, "not yet valid"):
            verify_package(pkg, t, self.rev)
        t2 = TrustStore()
        t2.add_publisher_key("acme-corp", "Acme", TrustedKey(kid, raw, "active", None, now - timedelta(seconds=5)))
        with self.assertRaisesRegex(TrustError, "expired"):
            verify_package(pkg, t2, self.rev)


class KeyRotation(Base):
    def test_rotation_workflow(self):
        old_pkg = signed_package(self.tmp, self.keys, name="old")
        new_priv = generate_private_key(); new_raw = raw_public_bytes(new_priv.public_key())
        new_id = key_id_for_raw(new_raw)
        # 1. publish new key alongside the old one
        self.keys.trust.add_publisher_key("acme-corp", "Acme Corp", TrustedKey(new_id, new_raw))
        new_pkg = sign_package(old_pkg, new_priv)
        self.assertEqual(self.verify(old_pkg).warnings, [])
        self.assertEqual(self.verify(new_pkg).key_id, new_id)
        # 2. retire the old key: old releases still verify but warn; new ones are clean
        self.keys.trust.retire_key("acme-corp", self.keys.pub_id)
        self.assertTrue(any("retired key" in w for w in self.verify(old_pkg).warnings))
        self.assertEqual(self.verify(new_pkg).warnings, [])
        # 3. remove the old key: old releases are no longer accepted
        self.keys.trust.remove_key("acme-corp", self.keys.pub_id)
        with self.assertRaises(TrustError):
            self.verify(old_pkg)
        self.assertTrue(self.verify(new_pkg))

    def test_compromised_old_key_revoked_overrides_trust_store(self):
        old_pkg = signed_package(self.tmp, self.keys)
        rev = self.keys.revocations(revoked_keys=[self.keys.pub_id], sequence=2)
        with self.assertRaisesRegex(RevokedError, "signing key"):
            verify_package(old_pkg, self.keys.trust, rev)

    def test_trust_store_unknown_ops(self):
        with self.assertRaises(TrustError):
            self.keys.trust.retire_key("acme-corp", "0" * 64)
        with self.assertRaises(TrustError):
            self.keys.trust.remove_key("nobody-here", self.keys.pub_id)


class Revocation(Base):
    def test_revoked_key(self):
        pkg = signed_package(self.tmp, self.keys)
        rev = self.keys.revocations(revoked_keys=[self.keys.pub_id])
        with self.assertRaisesRegex(RevokedError, "signing key"):
            verify_package(pkg, self.keys.trust, rev)

    def test_revoked_publisher(self):
        pkg = signed_package(self.tmp, self.keys)
        with self.assertRaisesRegex(RevokedError, "publisher"):
            verify_package(pkg, self.keys.trust, self.keys.revocations(revoked_publishers=["acme-corp"]))

    def test_revoked_package_version_only_affects_that_version(self):
        pkg = signed_package(self.tmp, self.keys)
        rev = self.keys.revocations(revoked_packages=[("demo-plugin", "1.2.3")])
        with self.assertRaisesRegex(RevokedError, "package"):
            verify_package(pkg, self.keys.trust, rev)
        newer = signed_package(self.tmp, self.keys, m=manifest(version="1.2.4"), name="n")
        self.assertTrue(verify_package(newer, self.keys.trust, rev))

    def test_revoked_digest(self):
        pkg = signed_package(self.tmp, self.keys)
        digest = self.verify(pkg).package_sha256
        with self.assertRaises(RevokedError):
            verify_package(pkg, self.keys.trust, self.keys.revocations(revoked_digests=[digest]))
        with_other = self.keys.revocations(revoked_digests=["1" * 64])
        self.assertTrue(verify_package(pkg, self.keys.trust, with_other))

    def test_revocation_list_is_mandatory_by_default(self):
        pkg = signed_package(self.tmp, self.keys)
        with self.assertRaisesRegex(RevokedError, "revocation list is required"):
            verify_package(pkg, self.keys.trust, None)

    def test_explicit_skip_is_reported_honestly(self):
        pkg = signed_package(self.tmp, self.keys)
        res = verify_package(pkg, self.keys.trust, None, skip_revocation_check=True)
        self.assertFalse(res.revocation_checked)
        self.assertTrue(any("skipped" in w for w in res.warnings))

    def test_revoked_check_precedes_nothing_unsigned_still_fails(self):
        with self.assertRaises(SignatureError):
            verify_package(unsigned_package(self.tmp), self.keys.trust, self.rev)

    def test_empty_list_revokes_nothing(self):
        self.assertTrue(self.verify(signed_package(self.tmp, self.keys)))


if __name__ == "__main__":
    unittest.main()
