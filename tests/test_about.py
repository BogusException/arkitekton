import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from arkitekton import advisor


class AboutTest(unittest.TestCase):
    def run_about(self, config_dir):
        out = StringIO()
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": config_dir}), redirect_stdout(out):
            code = advisor.run_about(None)
        return code, out.getvalue()

    def test_shows_version_source_and_baseline(self):
        with tempfile.TemporaryDirectory() as d:
            brain = Path(d) / "arkitekton"
            brain.mkdir()
            (brain / "VERSION").write_text("9.9.9+abc1234\n")
            (brain / "SOURCE").write_text("branch main\ncommit abc1234\nfrom /repo/arkitekton.git\ninstalled 2026-12-01T01:00:00\n")
            code, text = self.run_about(d)
        self.assertEqual(code, 0)
        self.assertIn("arkitekton 9.9.9+abc1234", text)
        self.assertIn("installed from:  main@abc1234  (/repo/arkitekton.git)", text)
        self.assertIn("baseline:", text)
        self.assertIn("model rule:", text)

    def test_an_install_without_a_source_file_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            code, text = self.run_about(d)
        self.assertEqual(code, 0)
        self.assertIn("installed from:  unknown", text)


if __name__ == "__main__":
    unittest.main()
