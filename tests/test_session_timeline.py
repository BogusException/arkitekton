import json
import tempfile
import unittest
from pathlib import Path

from arkitekton import journal


def call(path, msg_id, model, effort, stamp, out=1_000_000):
    """One assistant line. Real transcripts repeat the same message id once per content block."""
    entry = {"timestamp": stamp, "effort": effort, "message": {
        "role": "assistant", "id": msg_id, "model": model,
        "usage": {"input_tokens": 0, "output_tokens": out, "cache_read_input_tokens": 0,
                  "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0}}}}
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")


class SessionTimelineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "t.jsonl"

    def test_a_repeated_message_id_is_counted_once(self):
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        runs = journal.session_timeline(str(self.path), "opus")
        self.assertEqual(runs[0]["calls"], 1)
        # 1M output tokens: sonnet 10.00, opus 20.00 per 1M
        self.assertAlmostEqual(runs[0]["actual_usd"], 10.0)
        self.assertAlmostEqual(runs[0]["baseline_usd"], 20.0)

    def test_a_model_or_effort_change_starts_a_new_run(self):
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        call(self.path, "m2", "claude-haiku-5-5", "medium", "2026-12-01T05:01:00Z")
        call(self.path, "m3", "claude-haiku-5-5", "high", "2026-12-01T05:02:00Z")
        runs = journal.session_timeline(str(self.path), "sonnet")
        self.assertEqual([(r["tier"], r["effort"], r["first_call"]) for r in runs],
                         [("sonnet", "medium", 1), ("haiku", "medium", 2), ("haiku", "high", 3)])

    def test_report_names_each_change(self):
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        call(self.path, "m2", "claude-haiku-5-5", "high", "2026-12-01T05:01:00Z")
        runs = journal.session_timeline(str(self.path), "opus")
        text = journal.format_session_timeline(runs, "abc", "opus", "test")
        self.assertIn("model    sonnet -> haiku", text)
        self.assertIn("effort   medium -> high", text)

    def test_baseline_model_session_says_why_the_saving_is_zero(self):
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        text = journal.format_session_timeline(journal.session_timeline(str(self.path), "sonnet"), "abc", "sonnet", "test")
        self.assertIn("saving is $0.00 by definition", text)

    def test_missing_transcript_gives_no_runs(self):
        self.assertEqual(journal.session_timeline(str(self.path), "opus"), [])



if __name__ == "__main__":
    unittest.main()


class PricingTest(unittest.TestCase):
    """The totals the Stop hook records must agree with the per-call report."""

    def setUp(self):
        import os
        from unittest import mock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = self.dir / "t.jsonl"

    def test_repeated_blocks_of_one_call_are_priced_once(self):
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        summary = journal.session_end("sonnet", 1, baseline_model="opus", transcript_path=str(self.path), session_id="s1")
        self.assertAlmostEqual(summary["cost_actual_usd"], 10.0)
        self.assertAlmostEqual(summary["cost_baseline_usd"], 20.0)

    def test_a_model_switch_is_priced_per_call_and_only_the_start_model_is_credited(self):
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        call(self.path, "m2", "claude-haiku-5-5", "medium", "2026-12-01T05:01:00Z")
        summary = journal.session_end("sonnet", 2, baseline_model="opus", transcript_path=str(self.path), session_id="s2")
        # sonnet 10.00 + haiku 0.50 per 1M output tokens, not 2 x sonnet
        self.assertAlmostEqual(summary["cost_actual_usd"], 10.5)
        # sonnet at opus (20.00) + the user's haiku run at its own cost (0.50)
        self.assertAlmostEqual(summary["cost_baseline_usd"], 20.5)

    def test_reprice_fixes_an_old_inflated_row(self):
        import sqlite3
        projects = self.dir / "projects" / "folder"
        projects.mkdir(parents=True)
        call(projects / "s3.jsonl", "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        call(projects / "s3.jsonl", "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        con = journal._ensure_sessions_db(journal._sessions_db_path())
        con.execute("INSERT INTO sessions (date, project, model, baseline_model, turns, cost_actual_usd, cost_baseline_usd, session_id) "
                    "VALUES ('2026-12-01', 'p', 'sonnet', 'opus', 1, 20.0, 40.0, 's3')")
        con.execute("INSERT INTO sessions (date, project, model, baseline_model, turns, cost_actual_usd, cost_baseline_usd, session_id) "
                    "VALUES ('2026-12-01', 'p', 'sonnet', 'opus', 1, 5.0, 9.0, 'gone')")
        con.commit()
        con.close()
        self.assertEqual(journal.reprice_sessions(), (1, 1, 0))
        con = sqlite3.connect(journal._sessions_db_path())
        rows = dict(con.execute("SELECT session_id, cost_actual_usd FROM sessions").fetchall())
        con.close()
        self.assertAlmostEqual(rows["s3"], 10.0)
        self.assertAlmostEqual(rows["gone"], 5.0)

    def test_a_session_whose_first_reply_came_from_another_model_saves_nothing(self):
        # The wrapper picked sonnet, but /model fable ran before the first reply: the user's choice.
        call(self.path, "m1", "claude-fable-5-2", "medium", "2026-12-01T05:00:00Z")
        summary = journal.session_end("sonnet", 1, baseline_model="opus", transcript_path=str(self.path), session_id="s4")
        self.assertAlmostEqual(summary["cost_actual_usd"], 40.0)
        self.assertAlmostEqual(summary["cost_baseline_usd"], 40.0)

    def test_subagent_calls_are_counted_at_their_real_cost_on_both_sides(self):
        call(self.path, "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        sub = self.dir / "t" / "subagents"
        sub.mkdir(parents=True)
        call(sub / "agent-1.jsonl", "a1", "claude-haiku-5-5", "medium", "2026-12-01T05:00:30Z")
        summary = journal.session_end("sonnet", 1, baseline_model="opus", transcript_path=str(self.path), session_id="s5")
        self.assertAlmostEqual(summary["cost_actual_usd"], 10.5)
        self.assertAlmostEqual(summary["cost_baseline_usd"], 20.5)

    def test_reprice_keeps_one_row_per_old_snapshot_session(self):
        import sqlite3
        con = journal._ensure_sessions_db(journal._sessions_db_path())
        for date, turns, cost in (("2026-11-28T01", 10, 1.0), ("2026-11-28T02", 20, 2.0),
                                  ("2026-11-28T03", 30, 3.0), ("2026-11-28T04", 4, 0.5)):
            con.execute("INSERT INTO sessions (date, project, model, baseline_model, turns, cost_actual_usd, "
                        "cost_baseline_usd) VALUES (?, 'p', 'sonnet', 'sonnet', ?, ?, ?)", (date, turns, cost, cost))
        con.commit()
        con.close()
        self.assertEqual(journal.reprice_sessions(), (0, 0, 2))
        totals = journal.query_savings()
        self.assertEqual(totals["sessions"], 2)
        self.assertAlmostEqual(totals["actual_usd"], 3.5)

    def test_reprice_rebuilds_the_baseline_from_the_model_history(self):
        import sqlite3
        projects = self.dir / "projects" / "folder"
        projects.mkdir(parents=True)
        with open(projects / "earlier.jsonl", "w") as f:
            f.write(json.dumps({"timestamp": "2026-11-30T00:00:00Z", "type": "user", "message": {
                "role": "user", "content": "<local-command-stdout>Set model to `Sonnet 5.5` and saved as your "
                                           "default for new sessions</local-command-stdout>"}}) + "\n")
        call(projects / "s6.jsonl", "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        con = journal._ensure_sessions_db(journal._sessions_db_path())
        con.execute("INSERT INTO sessions (date, project, model, baseline_model, turns, cost_actual_usd, "
                    "cost_baseline_usd, session_id) VALUES ('2026-12-01', 'p', 'sonnet', 'opus', 1, 10.0, 20.0, 's6')")
        con.commit()
        con.close()
        journal.reprice_sessions()
        con = sqlite3.connect(journal._sessions_db_path())
        base, source = con.execute("SELECT cost_baseline_usd, baseline_source FROM sessions WHERE session_id='s6'").fetchone()
        con.close()
        # Sonnet was the saved default, so a Sonnet session saved nothing.
        self.assertAlmostEqual(base, 10.0)
        self.assertIn("/model history", source)

    def test_reprice_claims_nothing_before_the_first_saved_model(self):
        import sqlite3
        projects = self.dir / "projects" / "folder"
        projects.mkdir(parents=True)
        with open(projects / "later.jsonl", "w") as f:
            f.write(json.dumps({"timestamp": "2026-12-05T00:00:00Z", "type": "user", "message": {
                "role": "user", "content": "<local-command-stdout>Set model to `Opus 5.5` and saved as your "
                                           "default for new sessions</local-command-stdout>"}}) + "\n")
        call(projects / "s7.jsonl", "m1", "claude-sonnet-5-5", "medium", "2026-12-01T05:00:00Z")
        con = journal._ensure_sessions_db(journal._sessions_db_path())
        con.execute("INSERT INTO sessions (date, project, model, baseline_model, turns, cost_actual_usd, "
                    "cost_baseline_usd, session_id) VALUES ('2026-12-01', 'p', 'sonnet', 'opus', 1, 10.0, 20.0, 's7')")
        con.commit()
        con.close()
        journal.reprice_sessions()
        con = sqlite3.connect(journal._sessions_db_path())
        base, source = con.execute("SELECT cost_baseline_usd, baseline_source FROM sessions WHERE session_id='s7'").fetchone()
        con.close()
        self.assertAlmostEqual(base, 10.0)
        self.assertIn("unknown", source)
