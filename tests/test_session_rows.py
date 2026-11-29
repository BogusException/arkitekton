import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architekton import journal


def transcript(path, turns):
    with open(path, "w") as f:
        for i in range(turns):
            f.write(json.dumps({"message": {"role": "user"}}) + "\n")
            f.write(json.dumps({"message": {"role": "assistant", "usage": {
                "input_tokens": 100, "output_tokens": 1000,
                "cache_read_input_tokens": 50000,
                "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0}}}}) + "\n")


class SessionRowsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def rows(self):
        con = sqlite3.connect(self.dir / "architekton" / "sessions.db")
        data = con.execute("SELECT session_id, turns, cost_actual_usd FROM sessions").fetchall()
        con.close()
        return data

    def test_every_turn_of_one_session_updates_one_row(self):
        t = self.dir / "t.jsonl"
        for turns in (1, 2, 3):
            transcript(t, turns)
            journal.session_end("sonnet", turns, transcript_path=str(t), session_id="abc")
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], 3)

    def test_cost_grows_with_turns(self):
        t = self.dir / "t.jsonl"
        transcript(t, 1)
        first = journal.session_end("sonnet", 1, transcript_path=str(t), session_id="abc")["cost_actual_usd"]
        transcript(t, 4)
        later = journal.session_end("sonnet", 4, transcript_path=str(t), session_id="abc")["cost_actual_usd"]
        self.assertGreater(later, first)

    def test_two_sessions_make_two_rows(self):
        t = self.dir / "t.jsonl"
        transcript(t, 2)
        journal.session_end("sonnet", 2, transcript_path=str(t), session_id="a")
        journal.session_end("haiku", 2, transcript_path=str(t), session_id="b")
        self.assertEqual(len(self.rows()), 2)

    def test_old_snapshots_are_left_out_of_totals_but_short_ones_kept(self):
        t = self.dir / "t.jsonl"
        transcript(t, 2)
        journal.session_end("sonnet", 2, transcript_path=str(t))          # legacy short: counted
        journal.session_end("sonnet", 40, transcript_path=str(t))         # legacy long: left out
        journal.session_end("sonnet", 40, transcript_path=str(t), session_id="new")  # new: counted
        data = journal.query_savings()
        self.assertEqual(data["sessions"], 2)
        self.assertEqual(data["excluded_legacy"], 1)
        self.assertEqual(journal.query_savings(include_legacy=True)["sessions"], 3)

    def test_state_file_is_written_for_the_statusline(self):
        t = self.dir / "t.jsonl"
        transcript(t, 2)
        summary = journal.session_end("haiku", 2, transcript_path=str(t), session_id="abc")
        journal.write_session_state("abc", summary, "haiku", 2, seconds=0.05)
        data = json.loads((self.dir / "architekton" / "state" / "session-abc.json").read_text())
        self.assertEqual(data["model"], "haiku")
        self.assertGreater(data["saved_usd"], 0)


if __name__ == "__main__":
    unittest.main()
