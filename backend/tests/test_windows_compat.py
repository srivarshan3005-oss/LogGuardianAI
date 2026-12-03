"""Regression tests for the Windows-compatibility fixes.

They run on any OS (plain unittest, no third-party imports): Windows is *emulated* by patching ``winproc.is_windows`` and by
temporarily removing ``os.getuid`` / changing ``sys.platform``. Emulation proves the logic, NOT that real Windows behaves -
that is what ``verify-windows.ps1`` on a real Windows 11 machine is for.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.services import winproc


class _NoGetuid:
    """Context manager that removes os.getuid, as on Windows."""

    def __enter__(self):
        self.saved = getattr(os, "getuid", None)
        if self.saved is not None:
            del os.getuid
        return self

    def __exit__(self, *exc):
        if self.saved is not None:
            os.getuid = self.saved


class MinimalEnvTests(unittest.TestCase):
    def test_posix_is_a_strict_noop(self):
        base = {"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": "/x"}
        with mock.patch.object(winproc, "is_windows", return_value=False):
            self.assertIs(winproc.minimal_env(base, temp_dir="/t", prepend_path="/p"), base)
            self.assertEqual(base, {"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": "/x"})

    def test_windows_adds_essentials_and_never_copies_secrets(self):
        fake = {"SYSTEMROOT": r"C:\Windows", "COMSPEC": r"C:\Windows\system32\cmd.exe", "JWT_SECRET": "must-not-leak",
                "AI_KEY_ENCRYPTION_SECRET": "must-not-leak", "DATABASE_URL": "postgresql://u:p@h/db", "PATH": r"C:\Windows"}
        with mock.patch.object(winproc, "is_windows", return_value=True), mock.patch.dict(os.environ, fake, clear=True):
            env = winproc.minimal_env({"PATH": os.environ["PATH"]}, temp_dir=r"C:\work")
        self.assertEqual(env["SYSTEMROOT"], r"C:\Windows")
        self.assertEqual((env["TEMP"], env["TMP"]), (r"C:\work", r"C:\work"))
        self.assertFalse({"JWT_SECRET", "AI_KEY_ENCRYPTION_SECRET", "DATABASE_URL"} & set(env), env)

    def test_windows_replaces_posix_placeholder_path_and_prepends_tool_dir(self):
        with mock.patch.object(winproc, "is_windows", return_value=True), \
                mock.patch.dict(os.environ, {"PATH": r"C:\Windows\System32"}, clear=True):
            env = winproc.minimal_env({"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": "/x"}, prepend_path=r"C:\piper")
            self.assertTrue(env["PATH"].startswith(r"C:\piper" + os.pathsep), env["PATH"])
            self.assertIn(r"C:\Windows\System32", env["PATH"])
            self.assertNotIn("/usr/bin", env["PATH"])
            plain = winproc.minimal_env({"PATH": "/usr/bin:/bin"})
            self.assertEqual(plain["PATH"], r"C:\Windows\System32")


class ResolveExecutableTests(unittest.TestCase):
    def test_windows_finds_exe_when_configured_path_has_no_extension(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "piper.exe"
            exe.write_bytes(b"MZ")
            exe.chmod(0o755)
            configured = str(Path(d) / "piper")        # the shipped default has no extension
            with mock.patch.object(winproc, "is_windows", return_value=True):
                self.assertEqual(winproc.resolve_executable(configured), exe)
            with mock.patch.object(winproc, "is_windows", return_value=False):
                self.assertIsNone(winproc.resolve_executable(configured), "POSIX must stay strict")

    def test_exact_path_still_wins_and_missing_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "piper"
            exe.write_bytes(b"#!/bin/sh\n")
            exe.chmod(0o755)
            self.assertEqual(winproc.resolve_executable(exe), exe)
            self.assertIsNone(winproc.resolve_executable(Path(d) / "nope"))


class SandboxFailsClosedWithoutPosixApisTests(unittest.TestCase):
    """Windows has no os.getuid. Selecting/constructing the sandbox backend must report 'unavailable', never crash."""

    def test_backend_is_constructible_without_getuid(self):
        from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
        with _NoGetuid():
            self.assertFalse(hasattr(os, "getuid"))
            backend = LinuxNamespaceBackend()          # raised AttributeError before the fix
            self.assertIn("lgplugins-0", backend.work_root)

    def test_select_backend_on_non_linux_returns_unavailable_with_actionable_reason(self):
        from app.plugins.runtime import config as rtconfig
        from app.plugins.runtime.errors import IsolationUnavailable
        with _NoGetuid(), mock.patch.object(sys, "platform", "win32"):
            backend = rtconfig.select_backend(None)
            ok, why = backend.static_check()
        self.assertFalse(ok)
        self.assertIn("WSL2", why)
        with self.assertRaises(IsolationUnavailable):
            backend.run(None, {}, {})

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux-only: confirms Linux behaviour is unchanged")
    def test_select_backend_on_linux_is_unchanged(self):
        from app.plugins.runtime import config as rtconfig
        from app.plugins.runtime.backend_linux import LinuxNamespaceBackend
        self.assertIsInstance(rtconfig.select_backend(None), (LinuxNamespaceBackend, rtconfig.UnavailableBackend))


if __name__ == "__main__":
    unittest.main()
