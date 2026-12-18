import argparse
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from arkitekton import doctor


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.claude_dir = Path(self.tmp.name)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.claude_dir)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_hooks_missing_is_a_failure(self):
        (self.claude_dir / "settings.json").write_text("{}")
        self.assertEqual(doctor.check_hooks()[0], "fail")

    def test_hooks_present_passes(self):
        (self.claude_dir / "settings.json").write_text("arkitekton-warn.sh cost-journal.sh")
        self.assertEqual(doctor.check_hooks()[0], "ok")

    def test_wrapper_not_first_is_a_failure(self):
        other = self.claude_dir / "claude"
        other.write_text("#!/bin/sh\n")
        other.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(self.claude_dir)}):
            status, _, detail, fix = doctor.check_wrapper_first()
        self.assertEqual(status, "fail")
        self.assertIn(str(other), detail)
        self.assertIn("PATH", fix)

    def test_wrapper_first_passes(self):
        wrapper = self.claude_dir / "claude"
        wrapper.write_text("#!/bin/sh\n# arkitekton-wrapper\n")
        wrapper.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(self.claude_dir)}):
            self.assertEqual(doctor.check_wrapper_first()[0], "ok")

    def test_quiet_line_names_a_failed_check(self):
        flagged = ("warn", "PATH has no repeated entries", "repeated: /x", "open a new shell")
        stderr = io.StringIO()
        with mock.patch.object(doctor, "run_checks", return_value=[flagged]), \
                contextlib.redirect_stderr(stderr):
            code = doctor.run_doctor(argparse.Namespace(quiet=True, fix=False))
        self.assertEqual(code, 0)
        self.assertEqual(
            stderr.getvalue(),
            "[arkitekton] WARN: check failed: PATH has no repeated entries (repeated: /x). Fix: open a new shell\n",
        )

    def test_bypass_notice_fires_once_per_session(self):
        env = {k: v for k, v in os.environ.items() if k not in ("ARKITEKTON_MODEL", "ARKITEKTON_DISABLE")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNotNone(doctor.bypass_notice("s1"))
            self.assertIsNone(doctor.bypass_notice("s1"))
            self.assertIsNotNone(doctor.bypass_notice("s2"))

    def test_no_bypass_notice_when_wrapper_set_the_model(self):
        with mock.patch.dict(os.environ, {"ARKITEKTON_MODEL": "sonnet"}):
            self.assertIsNone(doctor.bypass_notice("s1"))


if __name__ == "__main__":
    unittest.main()
