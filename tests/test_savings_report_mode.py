import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architekton import advisor, config


class SavingsReportModeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp.name, "ARCHITEKTON_MODEL": "haiku"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = Path(tmp.name)

    def fire(self, event, mode):
        config.set_global_value("savings.report", mode)
        payload = json.dumps({"session_id": "abc", "transcript_path": "", "hook_event_name": event})
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(payload)), contextlib.redirect_stdout(out):
            advisor.run_session_end(type("A", (), {"model": None})())
        state = self.dir / "architekton" / "state" / "session-abc.json"
        return out.getvalue(), state.exists()

    def test_turn_mode_shows_on_every_turn_not_at_the_end(self):
        shown, state = self.fire("Stop", "turn")
        self.assertIn("ark:", shown)
        self.assertTrue(state)
        shown, _ = self.fire("SessionEnd", "turn")
        self.assertEqual(shown, "")

    def test_session_mode_is_quiet_each_turn_and_shows_once_at_the_end(self):
        shown, state = self.fire("Stop", "session")
        self.assertEqual(shown, "")
        self.assertFalse(state)
        shown, state = self.fire("SessionEnd", "session")
        self.assertIn("ark:", shown)
        self.assertTrue(state)

    def test_off_mode_only_records(self):
        for event in ("Stop", "SessionEnd"):
            shown, state = self.fire(event, "off")
            self.assertEqual(shown, "")
            self.assertFalse(state)


if __name__ == "__main__":
    unittest.main()
