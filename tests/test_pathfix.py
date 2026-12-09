import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from arkitekton import doctor, pathfix


class PathFixTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.home / ".claude")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_spelling_of_the_wrapper_dir_counts(self):
        text = (
            'export PATH="$HOME/bin:$PATH"\n'
            'export PATH="/home/someone/bin:$PATH"\n'
            'export PATH=~/bin:$PATH\n'
            'export PATH="${HOME}/bin:$PATH"\n'
        ).replace("/home/someone", str(self.home))
        self.assertEqual(pathfix.prepend_lines(text), [0, 1, 2, 3])

    def test_multi_directory_line_is_left_alone(self):
        text = 'export PATH="$HOME/bin:$HOME/.local/bin:$PATH"\n'
        self.assertEqual(pathfix.prepend_lines(text), [])

    def test_dedupe_keeps_last_and_drops_marker_of_removed_lines(self):
        text = (
            f"{pathfix.MARKER}\n"
            'export PATH="$HOME/bin:$PATH"\n'
            'export PATH="$HOME/bin:$PATH"\n'
            f"{pathfix.MARKER}\n"
            'export PATH="$HOME/bin:$PATH"\n'
        )
        fixed, removed = pathfix.dedupe_text(text)
        self.assertEqual(removed, 2)
        self.assertEqual(fixed, f'{pathfix.MARKER}\nexport PATH="$HOME/bin:$PATH"\n')

    def test_fix_profile_backs_up_and_leaves_one_line(self):
        profile = self.home / ".bashrc"
        original = 'export PATH="$HOME/bin:$PATH"\nexport PATH="$HOME/bin:$PATH"\n'
        profile.write_text(original)
        message = pathfix.fix_profile(profile)
        self.assertIn("removed 1", message)
        self.assertEqual(profile.read_text(), 'export PATH="$HOME/bin:$PATH"\n')
        backups = list((self.home / "backups").glob(".bashrc.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), original)

    def test_fix_profile_is_a_no_op_for_one_line(self):
        profile = self.home / ".bashrc"
        profile.write_text('export PATH="$HOME/bin:$PATH"\n')
        self.assertIsNone(pathfix.fix_profile(profile))
        self.assertFalse((self.home / "backups").exists())

    def test_doctor_warns_on_duplicate_profile_lines_and_fix_clears_them(self):
        (self.home / ".bashrc").write_text('export PATH="$HOME/bin:$PATH"\nexport PATH="$HOME/bin:$PATH"\n')
        self.assertEqual(doctor.check_profile_path()[0], "warn")
        pathfix.fix_profile(self.home / ".bashrc")
        self.assertEqual(doctor.check_profile_path()[0], "ok")

    def test_live_path_repeats_are_a_warning(self):
        with mock.patch.dict(os.environ, {"PATH": "/a:/b:/a"}):
            self.assertEqual(doctor.check_live_path()[0], "warn")
        with mock.patch.dict(os.environ, {"PATH": "/a:/b"}):
            self.assertEqual(doctor.check_live_path()[0], "ok")


if __name__ == "__main__":
    unittest.main()
