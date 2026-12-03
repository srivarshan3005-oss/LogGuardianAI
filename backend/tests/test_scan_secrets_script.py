"""Regression tests for scripts/scan_secrets.py (both bugs below were found by negative controls, not by inspection)."""
import importlib.util
import pathlib
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "scan_secrets.py"
spec = importlib.util.spec_from_file_location("scan_secrets", SCRIPT)
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)


def scan_text(name: str, text: str):
    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        (root / ".gitignore").write_text(".env\n")
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return ss.scan(root)


class ScanSecretsTests(unittest.TestCase):
    def test_prefixed_variable_names_are_caught(self):
        # regression: a leading \b made DB_PASSWORD / JWT_SECRET invisible
        findings, _ = scan_text("app/cfg.py", 'DB_PASSWORD = "Sup3rS3cretValue99"\n')
        self.assertEqual(len(findings), 1, findings)

    def test_provider_key_patterns_are_caught(self):
        findings, _ = scan_text("app/k.py", 'K = "ghp_' + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8" + '"\n')
        self.assertEqual(len(findings), 1, findings)

    def test_identifiers_urls_and_documented_dev_password_are_not_secrets(self):
        for line in ('token_param = "max_completion_tokens"\n', 'oauth = Scheme(tokenUrl="/api/auth/login")\n',
                     "const TOKEN_KEY = 'logguardian_token'\n", "password='logguardian_dev'\n"):
            findings, _ = scan_text("app/ok.py", line)
            self.assertEqual(findings, [], line)

    def test_matches_inside_test_files_are_informational_only(self):
        findings, fixtures = scan_text("tests/test_x.py", 'DB_PASSWORD = "Sup3rS3cretValue99"\n')
        self.assertEqual(findings, [])
        self.assertEqual(len(fixtures), 1)

    def test_missing_gitignore_entry_for_env_is_a_finding(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(ss.env_ignored(pathlib.Path(d)))


if __name__ == "__main__":
    unittest.main()
