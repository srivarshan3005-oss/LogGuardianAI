"""Revocation list verification, trust store persistence, anti-rollback and CLI workflows."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import timedelta

from app.plugins.canonical import canonical_json, format_time, utcnow
from app.plugins.cli import main as cli_main
from app.plugins.errors import RevocationListError, TrustError
from app.plugins.revocation import (RevocationState, create_revocation_document, load_revocations,
                                    verify_revocation_document)
from app.plugins.signing import (DOMAIN_PACKAGE, generate_private_key, key_id_for_raw, raw_public_bytes, sign_document)
from app.plugins.trust import TrustStore, TrustedKey
from tests.plugin_sec_helpers import Keys, manifest, write_source


def doc_bytes(keys, **kw):
    kw.setdefault("sequence", 1)
    return canonical_json(create_revocation_document(keys.rev_priv, **kw))


class RevocationListVerification(unittest.TestCase):
    def setUp(self):
        self.k = Keys()

    def verify(self, data, **kw):
        return verify_revocation_document(data, self.k.trust, **kw)

    def test_roundtrip_contents(self):
        rl = self.verify(doc_bytes(self.k, revoked_keys=["a" * 64], revoked_publishers=["bad-corp"],
                                   revoked_packages=[("some-plugin", "1.0.0")], revoked_digests=["b" * 64]))
        self.assertEqual((rl.sequence, len(rl.keys), len(rl.publishers), len(rl.packages), len(rl.digests)), (1, 1, 1, 1, 1))
        self.assertTrue(rl.key_revoked("a" * 64)); self.assertFalse(rl.key_revoked("c" * 64))
        self.assertTrue(rl.package_revoked("some-plugin", "1.0.0", "0" * 64))
        self.assertFalse(rl.package_revoked("some-plugin", "1.0.1", "0" * 64))

    def test_body_tamper_detected(self):
        env = json.loads(doc_bytes(self.k, revoked_keys=["a" * 64]))
        env["body"]["revoked_keys"] = []
        with self.assertRaisesRegex(RevocationListError, "signature is invalid"):
            self.verify(canonical_json(env))
        env = json.loads(doc_bytes(self.k)); env["body"]["sequence"] = 99
        with self.assertRaises(RevocationListError):
            self.verify(canonical_json(env))

    def test_signature_by_untrusted_key_rejected(self):
        attacker = generate_private_key()
        data = canonical_json(create_revocation_document(attacker, sequence=1))
        with self.assertRaisesRegex(RevocationListError, "trusted revocation authority"):
            self.verify(data)

    def test_publisher_key_cannot_sign_revocations(self):
        data = canonical_json(create_revocation_document(self.k.pub_priv, sequence=1))
        with self.assertRaises(RevocationListError):
            self.verify(data)

    def test_package_signature_cannot_be_replayed_as_revocation_signature(self):
        env = json.loads(doc_bytes(self.k))
        env["signature"]["value"] = sign_document(self.k.rev_priv, DOMAIN_PACKAGE, env["body"])
        with self.assertRaisesRegex(RevocationListError, "signature is invalid"):
            self.verify(canonical_json(env))

    def test_expired_future_and_too_long(self):
        old = utcnow() - timedelta(days=40)
        with self.assertRaisesRegex(RevocationListError, "expired"):
            self.verify(doc_bytes(self.k, issued_at=old, valid_days=30))
        with self.assertRaisesRegex(RevocationListError, "future"):
            self.verify(doc_bytes(self.k, issued_at=utcnow() + timedelta(days=1)))
        with self.assertRaisesRegex(RevocationListError, "90 days"):
            create = lambda: doc_bytes(self.k, valid_days=91)
            create()
        # the signer itself refuses to create what the verifier would reject
    def test_signer_refuses_invalid_body(self):
        with self.assertRaises(RevocationListError):
            create_revocation_document(self.k.rev_priv, sequence=0)
        with self.assertRaises(RevocationListError):
            create_revocation_document(self.k.rev_priv, sequence=1, revoked_keys=["not-hex"])
        with self.assertRaises(RevocationListError):
            create_revocation_document(self.k.rev_priv, sequence=1, revoked_publishers=["Bad Id"])
        with self.assertRaises(RevocationListError):
            create_revocation_document(self.k.rev_priv, sequence=1, revoked_packages=[("x-plugin", "1.0")])
        with self.assertRaises(RevocationListError):
            create_revocation_document(self.k.rev_priv, sequence=1, revoked_digests=["ABC"])
        with self.assertRaises(RevocationListError):
            create_revocation_document(self.k.rev_priv, sequence=1, reason_default="")

    def test_min_sequence_rollback(self):
        data = doc_bytes(self.k, sequence=5)
        self.assertEqual(self.verify(data, min_sequence=5).sequence, 5)
        with self.assertRaisesRegex(RevocationListError, "rollback"):
            self.verify(data, min_sequence=6)

    def test_authority_key_window(self):
        t = TrustStore()
        raw = raw_public_bytes(self.k.rev_priv.public_key())
        t.add_revocation_authority(TrustedKey(key_id_for_raw(raw), raw, "active", None, utcnow() - timedelta(seconds=1)))
        with self.assertRaises(RevocationListError):
            verify_revocation_document(doc_bytes(self.k), t)

    def test_malformed_envelopes(self):
        good = json.loads(doc_bytes(self.k))
        variants = [b"", b"[]", b"{}", b"nope", b'{"body":{},"signature":{}}',
                    json.dumps(dict(good, extra=1)).encode(),
                    json.dumps({"body": good["body"]}).encode(),
                    json.dumps(dict(good, signature=dict(good["signature"], algorithm="rsa"))).encode(),
                    json.dumps(dict(good, signature=dict(good["signature"], key_id=5))).encode(),
                    b'{"body":{"a":1,"a":2},"signature":{}}']
        for v in variants:
            with self.assertRaises(RevocationListError, msg=v[:40]):
                self.verify(v)

    def test_oversize_list_rejected(self):
        with self.assertRaises(RevocationListError):
            self.verify(b"{" + b" " * (1024 * 1024 + 10) + b"}")

    def test_entry_count_cap(self):
        with self.assertRaises(RevocationListError):
            create_revocation_document(self.k.rev_priv, sequence=1,
                                       revoked_digests=[f"{i:064x}" for i in range(10_001)])

    def test_mutated_signature_bytes_all_rejected(self):
        data = bytearray(doc_bytes(self.k, revoked_keys=["a" * 64]))
        for i in range(0, len(data), 3):
            b = bytearray(data); b[i] ^= 0x01
            try:
                rl = self.verify(bytes(b))
            except RevocationListError:
                continue
            self.fail(f"mutation at {i} accepted")


class AntiRollbackState(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(); self.d = self._t.name; self.addCleanup(self._t.cleanup)
        self.k = Keys()

    def write(self, name, **kw):
        p = os.path.join(self.d, name)
        with open(p, "wb") as fh:
            fh.write(doc_bytes(self.k, **kw))
        return p

    def test_state_advances_and_blocks_older_lists(self):
        state = os.path.join(self.d, "state.json")
        new, old = self.write("new.json", sequence=7), self.write("old.json", sequence=3)
        self.assertEqual(load_revocations(new, self.k.trust, state_path=state).sequence, 7)
        self.assertEqual(RevocationState(state).highest(), 7)
        with self.assertRaisesRegex(RevocationListError, "rollback"):
            load_revocations(old, self.k.trust, state_path=state)
        self.assertEqual(load_revocations(new, self.k.trust, state_path=state).sequence, 7)   # same list is fine

    def test_failed_verification_does_not_advance_state(self):
        state = os.path.join(self.d, "state.json")
        p = self.write("expired.json", sequence=50, issued_at=utcnow() - timedelta(days=60))
        with self.assertRaises(RevocationListError):
            load_revocations(p, self.k.trust, state_path=state)
        self.assertEqual(RevocationState(state).highest(), 0)

    def test_corrupt_state_fails_closed(self):
        state = os.path.join(self.d, "state.json")
        for junk in (b"garbage", b'{"highest_sequence":-1}', b'{"highest_sequence":true}', b'{"x":1}', b""):
            with open(state, "wb") as fh:
                fh.write(junk)
            with self.assertRaises(RevocationListError, msg=junk):
                load_revocations(self.write("a.json", sequence=1) if not os.path.exists(os.path.join(self.d, "a.json")) else os.path.join(self.d, "a.json"), self.k.trust, state_path=state)

    def test_missing_list_file(self):
        with self.assertRaises(RevocationListError):
            load_revocations(os.path.join(self.d, "nope.json"), self.k.trust)

    def test_state_never_decreases(self):
        s = RevocationState(os.path.join(self.d, "s.json"))
        s.record(9); s.record(4)
        self.assertEqual(s.highest(), 9)


class TrustStorePersistence(unittest.TestCase):
    def test_save_load_roundtrip(self):
        k = Keys()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "trust.json")
            k.trust.save(p)
            loaded = TrustStore.load(p)
            self.assertEqual(loaded.to_dict(), k.trust.to_dict())
            self.assertEqual([f for f in os.listdir(d)], ["trust.json"])     # no temp files left behind

    def test_load_rejects_malformed(self):
        k = Keys(); good = k.trust.to_dict()
        pub = good["publishers"]["acme-corp"]["keys"][0]
        bad_docs = [{}, [], dict(good, schema=2), dict(good, extra=1),
                    {**good, "publishers": {"acme-corp": {"name": "A", "keys": [dict(pub, key_id="0" * 64)]}}},
                    {**good, "publishers": {"acme-corp": {"name": "A", "keys": [dict(pub, status="trusted")]}}},
                    {**good, "publishers": {"Bad Id": {"name": "A", "keys": [pub]}}},
                    {**good, "publishers": {"acme-corp": {"name": "A", "keys": [dict(pub, not_before="2020-01-01")]}}},
                    {**good, "publishers": {"acme-corp": {"name": "A", "keys": [dict(pub, not_before="2030-01-01T00:00:00Z", not_after="2029-01-01T00:00:00Z")]}}},
                    {**good, "publishers": {"a-corp": {"name": "A", "keys": [pub]}, "b-corp": {"name": "B", "keys": [pub]}}}]
        with tempfile.TemporaryDirectory() as d:
            for i, doc in enumerate(bad_docs):
                p = os.path.join(d, f"t{i}.json")
                with open(p, "w") as fh:
                    json.dump(doc, fh)
                with self.assertRaises(TrustError, msg=str(i)):
                    TrustStore.load(p)

    def test_load_missing_and_garbage(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(TrustError):
                TrustStore.load(os.path.join(d, "none.json"))
            p = os.path.join(d, "g.json")
            with open(p, "w") as fh:
                fh.write("{{{")
            with self.assertRaises(TrustError):
                TrustStore.load(p)

    def test_invalid_publisher_inputs(self):
        k = Keys()
        key = TrustedKey(k.pub_id, raw_public_bytes(k.pub_priv.public_key()))
        with self.assertRaises(TrustError):
            TrustStore().add_publisher_key("BAD ID", "x", key)
        with self.assertRaises(TrustError):
            TrustStore().add_publisher_key("good-id", "", key)


class CliWorkflow(unittest.TestCase):
    PW = "correct horse battery staple"

    def setUp(self):
        self._t = tempfile.TemporaryDirectory(); self.d = self._t.name; self.addCleanup(self._t.cleanup)
        self.cwd = os.getcwd(); os.chdir(self.d); self.addCleanup(os.chdir, self.cwd)
        self._env = os.environ.get("LOGGUARDIAN_KEY_PASSPHRASE")
        os.environ["LOGGUARDIAN_KEY_PASSPHRASE"] = self.PW
        self.addCleanup(self._restore)

    def _restore(self):
        if self._env is None:
            os.environ.pop("LOGGUARDIAN_KEY_PASSPHRASE", None)
        else:
            os.environ["LOGGUARDIAN_KEY_PASSPHRASE"] = self._env

    def read_bytes(self, p):
        with open(p, "rb") as fh:
            return fh.read()

    def write_bytes(self, p, b):
        with open(p, "wb") as fh:
            fh.write(b)

    def write_text(self, p, t):
        with open(p, "w") as fh:
            fh.write(t)

    def dump(self, p, obj):
        self.write_text(p, json.dumps(obj))

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli_main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def provision(self):
        self.assertEqual(self.run_cli("init", "demo", "--id", "demo-plugin", "--publisher-id", "acme-corp")[0], 0)
        self.assertEqual(self.run_cli("keygen", "--out-dir", "keys", "--name", "pub")[0], 0)
        self.assertEqual(self.run_cli("keygen", "--out-dir", "keys", "--name", "rev")[0], 0)
        self.assertEqual(self.run_cli("trust-add", "--trust", "trust.json", "--public-key", "keys/pub.public.json",
                                      "--publisher-id", "acme-corp", "--publisher-name", "Acme")[0], 0)
        self.assertEqual(self.run_cli("trust-add", "--trust", "trust.json", "--public-key", "keys/rev.public.json",
                                      "--revocation-authority")[0], 0)
        self.assertEqual(self.run_cli("revocation-create", "--key", "keys/rev.private.pem", "--sequence", "1", "-o", "rev1.json")[0], 0)
        self.assertEqual(self.run_cli("build", "demo", "-o", "demo.lgpkg")[0], 0)
        self.assertEqual(self.run_cli("sign", "demo.lgpkg", "--key", "keys/pub.private.pem", "-o", "demo.signed.lgpkg")[0], 0)

    def verify(self, pkg="demo.signed.lgpkg", rev="rev1.json", *extra):
        return self.run_cli("verify", pkg, "--trust", "trust.json", "--revocations", rev, *extra)

    def test_full_lifecycle(self):
        self.provision()
        code, out, _ = self.verify()
        self.assertEqual(code, 0)
        self.assertIn("signature_verified: True", out); self.assertIn("execution_enabled: False", out)

    def test_json_output(self):
        self.provision()
        code, out, _ = self.run_cli("--json", "verify", "demo.signed.lgpkg", "--trust", "trust.json", "--revocations", "rev1.json")
        self.assertEqual(code, 0)
        self.assertFalse(json.loads(out)["execution_enabled"])

    def test_unsigned_rejected(self):
        self.provision()
        code, _, err = self.verify("demo.lgpkg")
        self.assertEqual(code, 1); self.assertIn("unsigned", err)

    def test_tampered_package_rejected(self):
        self.provision()
        data = bytearray(self.read_bytes("demo.signed.lgpkg"))
        data[len(data) // 3] ^= 0xFF
        self.write_bytes("tampered.lgpkg", bytes(data))
        self.assertEqual(self.verify("tampered.lgpkg")[0], 1)

    def test_revoked_key_rejected_via_cli(self):
        self.provision()
        kid = json.loads(self.read_bytes("keys/pub.public.json"))["key_id"]
        self.assertEqual(self.run_cli("revocation-create", "--key", "keys/rev.private.pem", "--sequence", "2",
                                      "--revoke-key", kid, "--reason", "key compromised", "-o", "rev2.json")[0], 0)
        code, _, err = self.verify(rev="rev2.json")
        self.assertEqual(code, 1); self.assertIn("revoked", err); self.assertIn("key compromised", err)

    def test_revoked_publisher_and_package_via_cli(self):
        self.provision()
        self.run_cli("revocation-create", "--key", "keys/rev.private.pem", "--sequence", "2",
                     "--revoke-publisher", "acme-corp", "-o", "rp.json")
        self.assertEqual(self.verify(rev="rp.json")[0], 1)
        self.run_cli("revocation-create", "--key", "keys/rev.private.pem", "--sequence", "3",
                     "--revoke-package", "demo-plugin@0.1.0", "-o", "rpk.json")
        self.assertEqual(self.verify(rev="rpk.json")[0], 1)

    def test_rollback_protection_via_cli_state(self):
        self.provision()
        self.run_cli("revocation-create", "--key", "keys/rev.private.pem", "--sequence", "5", "-o", "rev5.json")
        self.assertEqual(self.verify("demo.signed.lgpkg", "rev5.json", "--revocation-state", "st.json")[0], 0)
        code, _, err = self.verify("demo.signed.lgpkg", "rev1.json", "--revocation-state", "st.json")
        self.assertEqual(code, 1); self.assertIn("rollback", err)

    def test_revocations_required_unless_explicitly_skipped(self):
        self.provision()
        code, _, err = self.run_cli("verify", "demo.signed.lgpkg", "--trust", "trust.json")
        self.assertEqual(code, 2); self.assertIn("--revocations is required", err)
        code, out, err = self.run_cli("verify", "demo.signed.lgpkg", "--trust", "trust.json", "--no-revocation-check")
        self.assertEqual(code, 0); self.assertIn("WARNING", err); self.assertIn("revocation_checked: False", out)

    def test_inspect_does_not_claim_verification(self):
        self.provision()
        code, out, _ = self.run_cli("inspect", "demo.signed.lgpkg")
        self.assertEqual(code, 0)
        self.assertIn("signature_verified: False", out); self.assertIn("does not check signatures", out)

    def test_keygen_requires_explicit_passphrase_choice(self):
        os.environ.pop("LOGGUARDIAN_KEY_PASSPHRASE")
        code, _, err = self.run_cli("keygen", "--out-dir", "k", "--name", "x")
        self.assertEqual(code, 2); self.assertIn("--no-passphrase", err)
        self.assertEqual(self.run_cli("keygen", "--out-dir", "k", "--name", "x", "--no-passphrase")[0], 0)

    def test_keygen_never_overwrites(self):
        self.assertEqual(self.run_cli("keygen", "--out-dir", "k", "--name", "x")[0], 0)
        before = self.read_bytes("k/x.private.pem")
        self.assertNotEqual(self.run_cli("keygen", "--out-dir", "k", "--name", "x")[0], 0)
        self.assertEqual(self.read_bytes("k/x.private.pem"), before)

    def test_passphrase_file_and_wrong_passphrase(self):
        self.provision()
        os.environ["LOGGUARDIAN_KEY_PASSPHRASE"] = "wrong passphrase value"
        code, _, err = self.run_cli("sign", "demo.lgpkg", "--key", "keys/pub.private.pem", "-o", "x.lgpkg")
        self.assertEqual(code, 1); self.assertIn("passphrase", err)
        self.write_text("pw.txt", self.PW + "\n")
        os.environ.pop("LOGGUARDIAN_KEY_PASSPHRASE")
        self.assertEqual(self.run_cli("sign", "demo.lgpkg", "--key", "keys/pub.private.pem",
                                      "--passphrase-file", "pw.txt", "-o", "y.lgpkg")[0], 0)

    def test_no_passphrase_option_on_command_line(self):
        code, _, _ = self.run_cli("sign", "x", "--key", "k", "--passphrase", "secret", "-o", "o")
        self.assertEqual(code, 2)

    def test_sign_refuses_overwrite_and_bad_package(self):
        self.provision()
        self.assertEqual(self.run_cli("sign", "demo.lgpkg", "--key", "keys/pub.private.pem", "-o", "demo.signed.lgpkg")[0], 2)
        self.write_bytes("junk.lgpkg", b"junk" * 20)
        self.assertEqual(self.run_cli("sign", "junk.lgpkg", "--key", "keys/pub.private.pem", "-o", "z.lgpkg")[0], 1)

    def test_validate_command(self):
        self.provision()
        self.assertEqual(self.run_cli("validate", "demo")[0], 0)
        m = json.loads(self.read_bytes("demo/manifest.json")); m["id"] = "../bad"
        self.dump("bad.json", m)
        code, out, _ = self.run_cli("validate", "bad.json")
        self.assertEqual(code, 1); self.assertIn("id must match", out)
        self.write_text("dup.json", '{"id":"a","id":"b"}')
        self.assertEqual(self.run_cli("validate", "dup.json")[0], 1)
        v1 = {"id": "sample-log-reader", "name": "S", "version": "1.0.0", "publisher": "Local",
              "execution": "declarative", "capabilities": ["read_logs"], "permissions": ["read logs"]}
        self.dump("v1.json", v1)
        code, out, _ = self.run_cli("validate", "v1.json")
        self.assertEqual(code, 0); self.assertIn("schema_version: 1", out)

    def test_key_rotation_via_cli(self):
        self.provision()
        self.run_cli("keygen", "--out-dir", "keys", "--name", "pub2")
        self.run_cli("trust-add", "--trust", "trust.json", "--public-key", "keys/pub2.public.json",
                     "--publisher-id", "acme-corp", "--publisher-name", "Acme")
        self.run_cli("sign", "demo.lgpkg", "--key", "keys/pub2.private.pem", "-o", "demo.v2sig.lgpkg")
        old_id = json.loads(self.read_bytes("keys/pub.public.json"))["key_id"]
        self.assertEqual(self.run_cli("trust-retire", "--trust", "trust.json", "--publisher-id", "acme-corp", "--key-id", old_id)[0], 0)
        code, out, _ = self.verify()
        self.assertEqual(code, 0); self.assertIn("retired key", out)
        code, out, _ = self.verify("demo.v2sig.lgpkg")
        self.assertEqual(code, 0); self.assertNotIn("retired key", out)

    def test_revocation_verify_command(self):
        self.provision()
        self.assertEqual(self.run_cli("revocation-verify", "rev1.json", "--trust", "trust.json")[0], 0)
        data = self.read_bytes("rev1.json").decode().replace('"sequence":1', '"sequence":2')
        self.write_text("forged.json", data)
        self.assertEqual(self.run_cli("revocation-verify", "forged.json", "--trust", "trust.json")[0], 1)

    def test_package_contains_no_key_material(self):
        self.provision()
        blob = self.read_bytes("demo.signed.lgpkg")
        self.assertNotIn(b"PRIVATE KEY", blob)
        self.assertNotIn(self.read_bytes("keys/pub.private.pem"), blob)

    def test_private_key_file_permissions(self):
        self.provision()
        if os.name == "posix":
            self.assertEqual(oct(os.stat("keys/pub.private.pem").st_mode & 0o777), "0o600")

    def test_init_refuses_existing_directory(self):
        self.run_cli("init", "demo", "--id", "demo-plugin", "--publisher-id", "acme-corp")
        self.assertEqual(self.run_cli("init", "demo", "--id", "demo-plugin", "--publisher-id", "acme-corp")[0], 2)
        self.assertEqual(self.run_cli("init", "d2", "--id", "BAD ID", "--publisher-id", "acme-corp")[0], 2)

    def test_build_refuses_overwrite(self):
        self.provision()
        self.assertEqual(self.run_cli("build", "demo", "-o", "demo.lgpkg")[0], 2)


if __name__ == "__main__":
    unittest.main()
