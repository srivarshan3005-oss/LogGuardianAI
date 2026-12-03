"""Archive safety and package integrity: traversal, bombs, duplicates, tampering."""
import os
import random
import stat
import tempfile
import unittest
import zipfile

from app.plugins.archive import ArchiveLimits, read_archive, validate_entry_name, write_archive
from app.plugins.canonical import canonical_json
from app.plugins.errors import ArchiveError, IntegrityError
from app.plugins.integrity import build_integrity, verify_integrity
from tests.plugin_sec_helpers import (entries_of, manifest, patch_central_size, patch_flag_encrypted, raw_zip,
                                      rebuild, unsigned_package)

M = canonical_json(manifest())


def good_items(extra=()):
    ents = {"manifest.json": M, "files/a.txt": b"hello"}
    ents["INTEGRITY.json"] = canonical_json(build_integrity(ents))
    return [(k, v) for k, v in ents.items()] + list(extra)


class EntryNames(unittest.TestCase):
    def test_valid_names(self):
        for n in ("manifest.json", "INTEGRITY.json", "SIGNATURE.json", "files/a.txt", "files/dir/sub/x-y_z.py",
                  "files/a@1+2.txt"):
            validate_entry_name(n)

    def test_rejected_names(self):
        bad = ["../evil", "files/../../evil", "/etc/passwd", "files//a", "files/a/", "files\\a", "C:/x", "files/C:x",
               "files/./a", "files/.hidden", "files/.env", "files/a\x01b", "files/a\x7fb", "files/é.txt",
               "files/nul", "files/NUL.txt", "files/com1.log", "files/a.", "files/a b", "evil.py",
               "files", "files/", "", "files/" + "a" * 300, "a/" * 9 + "x", "manifest.json/x", "MANIFEST.json",
               "files/a:b", "files/..%2f", "files/a*b", "files/a?b", "files/a|b", "files/a<b"]
        for n in bad:
            with self.assertRaises(ArchiveError, msg=repr(n)):
                validate_entry_name(n)

    def test_depth_limit(self):
        with self.assertRaises(ArchiveError):
            validate_entry_name("files/" + "/".join("d" * 1 for _ in range(10)) + "/x")


class MaliciousArchives(unittest.TestCase):
    def rejects(self, data, limits=None, msg=""):
        with self.assertRaises(ArchiveError, msg=msg):
            read_archive(data, limits) if limits else read_archive(data)

    def test_good_archive_reads(self):
        out = read_archive(raw_zip(good_items()))
        self.assertEqual(set(out), {"manifest.json", "files/a.txt", "INTEGRITY.json"})

    def test_traversal_entries(self):
        for name in ("../escape.txt", "files/../../escape.txt", "/abs.txt", "files/..\\..\\x", "C:\\Windows\\x"):
            self.rejects(raw_zip(good_items([(name, b"x")])), msg=name)

    def test_duplicate_entries(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data = raw_zip(good_items([("files/a.txt", b"EVIL")]))
        self.rejects(data)

    def test_case_and_unicode_collisions(self):
        self.rejects(raw_zip(good_items([("files/A.txt", b"x")])))
        self.rejects(raw_zip(good_items([("files/readme.md", b"x"), ("files/README.MD", b"y")])))

    def test_symlink_and_special_files(self):
        for mode in (stat.S_IFLNK, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO, stat.S_IFSOCK):
            attr = (mode | 0o777) << 16
            self.rejects(raw_zip(good_items([("files/link", b"/etc/passwd", {"external_attr": attr})])), msg=oct(mode))

    def test_directory_entries(self):
        self.rejects(raw_zip(good_items([("files/sub/", b"")])))

    def test_encrypted_entries(self):
        self.rejects(patch_flag_encrypted(raw_zip(good_items())))

    def test_unsupported_compression(self):
        self.rejects(raw_zip(good_items([("files/b.bin", b"x" * 50, {"compress_type": zipfile.ZIP_LZMA})])))
        self.rejects(raw_zip(good_items([("files/c.bin", b"x" * 50, {"compress_type": zipfile.ZIP_BZIP2})])))

    def test_archive_comment_rejected(self):
        self.rejects(raw_zip(good_items(), comment=b"hidden payload"))

    def test_not_a_zip_and_truncation(self):
        for data in (b"", b"PK", b"not a zip at all" * 10, os.urandom(500)):
            self.rejects(data)
        full = raw_zip(good_items())
        self.rejects(full[: len(full) // 2])
        self.rejects(full[:-5])

    def test_non_bytes(self):
        for bad in (None, "text", 5, [b"x"]):
            self.rejects(bad)

    def test_entry_count_limit(self):
        items = [(f"files/f{i}.txt", b"x") for i in range(20)]
        self.rejects(raw_zip(items), ArchiveLimits(max_entries=10))

    def test_per_file_size_limit(self):
        self.rejects(raw_zip(good_items([("files/big.bin", os.urandom(2048))])), ArchiveLimits(max_file_bytes=1024))

    def test_total_size_limit(self):
        items = [(f"files/f{i}.bin", os.urandom(600)) for i in range(5)]
        self.rejects(raw_zip(items), ArchiveLimits(max_total_bytes=2000))

    def test_package_size_limit(self):
        self.rejects(raw_zip(good_items([("files/x.bin", os.urandom(4000))])), ArchiveLimits(max_package_bytes=1000))

    def test_compression_bomb_ratio(self):
        bomb = raw_zip(good_items([("files/zeros.bin", b"\0" * (3 * 1024 * 1024))]))
        self.assertLess(len(bomb), 20000)
        self.rejects(bomb)

    def test_bomb_beyond_total_limit(self):
        bomb = raw_zip([("files/z.bin", b"\0" * (6 * 1024 * 1024))])
        self.rejects(bomb)

    def test_lying_size_header_detected(self):
        data = raw_zip(good_items([("files/pad.bin", os.urandom(400))]))
        self.rejects(patch_central_size(data, 3))

    def test_overlapping_or_corrupt_offsets(self):
        data = bytearray(raw_zip(good_items()))
        i = data.find(b"PK\x01\x02")
        j = data.find(b"PK\x01\x02", i + 4)
        data[j + 42:j + 46] = data[i + 42:i + 46]        # point 2nd entry at 1st entry's data
        self.rejects(bytes(data))

    def test_fuzzed_bytes_never_crash_with_other_exception(self):
        rnd = random.Random(99)
        base = raw_zip(good_items())
        for _ in range(3000):
            b = bytearray(base)
            for _ in range(rnd.randint(1, 6)):
                b[rnd.randrange(len(b))] = rnd.randrange(256)
            try:
                read_archive(bytes(b))
            except ArchiveError:
                pass     # any other exception type would fail the test


class WriterAndDeterminism(unittest.TestCase):
    def test_deterministic(self):
        e = {"manifest.json": M, "files/a.txt": b"x", "files/b.txt": b"y"}
        self.assertEqual(write_archive(e), write_archive(dict(reversed(list(e.items())))))

    def test_writer_refuses_bad_names(self):
        with self.assertRaises(ArchiveError):
            write_archive({"../x": b"1"})

    def test_roundtrip(self):
        e = {"manifest.json": M, "files/a.txt": b"x" * 1000}
        self.assertEqual(read_archive(write_archive(e)), e)

    def test_entries_have_no_exec_or_symlink_bits(self):
        with zipfile.ZipFile(__import__("io").BytesIO(write_archive({"manifest.json": M}))) as zf:
            for i in zf.infolist():
                self.assertEqual(stat.S_IMODE(i.external_attr >> 16), 0o644)
                self.assertTrue(stat.S_ISREG(i.external_attr >> 16))


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pkg = unsigned_package(self.tmp.name, files={"a.txt": b"hello", "sub/b.txt": b"world"})
        self.ents = entries_of(self.pkg)

    def test_valid_package_passes(self):
        doc = verify_integrity(self.ents)
        self.assertEqual(set(doc["files"]), {"manifest.json", "files/a.txt", "files/sub/b.txt"})

    def test_modified_file_detected(self):
        e = dict(self.ents); e["files/a.txt"] = b"HELLO"
        with self.assertRaisesRegex(IntegrityError, "digest mismatch"):
            verify_integrity(e)

    def test_same_length_modification_detected(self):
        e = dict(self.ents); e["files/a.txt"] = b"hellO"
        with self.assertRaises(IntegrityError):
            verify_integrity(e)

    def test_modified_manifest_detected(self):
        e = dict(self.ents); e["manifest.json"] = e["manifest.json"].replace(b"1.2.3", b"9.9.9")
        with self.assertRaises(IntegrityError):
            verify_integrity(e)

    def test_extra_file_detected(self):
        e = dict(self.ents); e["files/backdoor.py"] = b"import os"
        with self.assertRaisesRegex(IntegrityError, "mismatch"):
            verify_integrity(e)

    def test_missing_file_detected(self):
        e = dict(self.ents); del e["files/sub/b.txt"]
        with self.assertRaises(IntegrityError):
            verify_integrity(e)

    def test_unexpected_top_level_entry(self):
        e = dict(self.ents); e["evil.sh"] = b"x"
        with self.assertRaises(IntegrityError):
            verify_integrity(e)

    def test_missing_integrity_file(self):
        e = dict(self.ents); del e["INTEGRITY.json"]
        with self.assertRaises(IntegrityError):
            verify_integrity(e)

    def test_integrity_must_not_list_signature_or_foreign_paths(self):
        import json
        for name in ("SIGNATURE.json", "INTEGRITY.json", "../x", "other/x"):
            doc = build_integrity(self.ents); doc["files"][name] = {"sha256": "0" * 64, "size": 0}
            e = dict(self.ents); e["INTEGRITY.json"] = canonical_json(doc)
            with self.assertRaises(IntegrityError, msg=name):
                verify_integrity(e)

    def test_malformed_integrity_documents(self):
        for raw in (b"{}", b"[]", b"not json", b'{"schema":1,"algorithm":"md5","files":{}}',
                    b'{"schema":2,"algorithm":"sha256","files":{}}',
                    b'{"schema":1,"algorithm":"sha256","files":{"manifest.json":{"sha256":"zz","size":1}}}',
                    b'{"schema":1,"algorithm":"sha256","files":{"manifest.json":{"sha256":"' + b"0" * 64 + b'","size":-1}}}',
                    b'{"schema":1,"schema":1,"algorithm":"sha256","files":{}}'):
            e = dict(self.ents); e["INTEGRITY.json"] = raw
            with self.assertRaises(IntegrityError, msg=raw[:40]):
                verify_integrity(e)

    def test_uppercase_digest_rejected(self):
        doc = build_integrity(self.ents)
        for v in doc["files"].values():
            v["sha256"] = v["sha256"].upper()
        e = dict(self.ents); e["INTEGRITY.json"] = canonical_json(doc)
        with self.assertRaises(IntegrityError):
            verify_integrity(e)

    def test_non_canonical_integrity_rejected(self):
        import json
        e = dict(self.ents); e["INTEGRITY.json"] = json.dumps(build_integrity(self.ents), indent=2).encode()
        with self.assertRaisesRegex(IntegrityError, "canonical"):
            verify_integrity(e)

    def test_wrong_size_claim_detected(self):
        doc = build_integrity(self.ents); doc["files"]["files/a.txt"]["size"] += 1
        e = dict(self.ents); e["INTEGRITY.json"] = canonical_json(doc)
        with self.assertRaises(IntegrityError):
            verify_integrity(e)


if __name__ == "__main__":
    unittest.main()
