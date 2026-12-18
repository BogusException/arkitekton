import argparse
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from arkitekton import advisor

TASKS = [{"id": "1", "title": "t", "prompt": "p", "model": "haiku", "thinking": "", "depends_on": []}]
EASY = "Rename the variable foo to bar in utils.py and fix the typo in the README."
HARD = ("Design and implement a distributed lock manager with fencing tokens. Prove its safety under "
        "network partitions and clock skew, refactor the architecture across all modules to support it, "
        "and write a threat model and a migration plan for existing users. Keep the plan to at most five tasks.")


def make_args(job, orchestrator_model=None):
    return argparse.Namespace(job=[job], orchestrator_model=orchestrator_model, worker_model=None,
                              max_parallel=None, timeout=None, thinking=None, plan_only=True)


class PlannerAdaptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = Path(tmp.name)

    def plan(self, args, start="sonnet"):
        cfg = advisor.config.load()
        cfg["job"]["orchestrator_model"] = start
        with mock.patch.object(advisor.config, "load", return_value=cfg), \
             mock.patch.object(advisor.orchestrator, "_find_real_claude", return_value="claude"), \
             mock.patch.object(advisor.orchestrator, "decompose", return_value=TASKS) as decompose, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            advisor.run_job(args)
        return decompose.call_args.kwargs["model"]

    def test_easy_job_moves_planner_down(self):
        self.assertEqual(self.plan(make_args(EASY)), "haiku")

    def test_hard_job_moves_planner_up(self):
        self.assertEqual(self.plan(make_args(HARD)), "opus")

    def test_explicit_model_is_used_as_given(self):
        self.assertEqual(self.plan(make_args(EASY, orchestrator_model="opus")), "opus")

    def test_adapt_off_keeps_the_start_model(self):
        cfg = advisor.config.load()
        cfg["job"].update({"orchestrator_model": "sonnet", "orchestrator_adapt": False})
        with mock.patch.object(advisor.config, "load", return_value=cfg), \
             mock.patch.object(advisor.orchestrator, "_find_real_claude", return_value="claude"), \
             mock.patch.object(advisor.orchestrator, "decompose", return_value=TASKS) as decompose, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            advisor.run_job(make_args(EASY))
        self.assertEqual(decompose.call_args.kwargs["model"], "sonnet")


class PlannerQuestionsTest(PlannerAdaptTest):
    """Questions are asked once, before any worker starts."""

    def run_with(self, side_effect, tty=False, answers=()):
        cfg = advisor.config.load()
        out = io.StringIO()
        with mock.patch.object(advisor.config, "load", return_value=cfg), \
             mock.patch.object(advisor.orchestrator, "_find_real_claude", return_value="claude"), \
             mock.patch.object(advisor.orchestrator, "decompose", side_effect=side_effect) as decompose, \
             mock.patch.object(advisor.sys.stdin, "isatty", return_value=tty), \
             mock.patch("builtins.input", side_effect=list(answers)), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = advisor.run_job(make_args(EASY))
        return rc, out.getvalue(), decompose

    QS = [{"question": "Which repo?", "recommendation": "arkitekton"}]

    def test_non_tty_prints_questions_and_stops(self):
        rc, out, decompose = self.run_with([advisor.orchestrator.PlannerQuestions(self.QS)])
        self.assertEqual(rc, 2)
        self.assertIn("Which repo?", out)
        self.assertIn("arkitekton", out)
        self.assertEqual(decompose.call_count, 1)

    def test_tty_asks_then_replans_with_answers(self):
        rc, _out, decompose = self.run_with(
            [advisor.orchestrator.PlannerQuestions(self.QS), TASKS], tty=True, answers=[""])
        self.assertEqual(rc, 0)
        second = decompose.call_args_list[1]
        self.assertIn("Which repo?", second.args[0])
        self.assertIn("arkitekton", second.args[0])  # empty answer takes the recommendation
        self.assertFalse(second.kwargs["allow_questions"])


class WorkerAllowedToolsTest(PlannerAdaptTest):
    """Lean workers skip user allow rules, so read-only Bash is allowed explicitly."""

    def worker_args(self, tools=None):
        cfg = advisor.config.load()
        if tools is not None:
            cfg["job"]["worker_allowed_tools"] = tools
        args = make_args(EASY)
        args.plan_only = False
        with mock.patch.object(advisor.config, "load", return_value=cfg), \
             mock.patch.object(advisor.orchestrator, "_find_real_claude", return_value="claude"), \
             mock.patch.object(advisor.orchestrator, "decompose", return_value=TASKS), \
             mock.patch.object(advisor.runner, "run", return_value=(1, 0, 0)) as run, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            advisor.run_job(args)
        return run.call_args.kwargs["extra_args"]

    def test_default_allowlist_is_passed_and_read_only(self):
        extra = self.worker_args()
        tools = extra[extra.index("--allowedTools") + 1:]
        self.assertIn("Bash(git status)", tools)
        for bad in ("git push", "git commit", "rm ", "find ", "git -C", "git branch *", "git remote *"):
            self.assertFalse(any(bad in tool for tool in tools), bad)

    def test_empty_list_passes_no_flag(self):
        self.assertNotIn("--allowedTools", self.worker_args(tools=[]))

    def test_schema_rejects_non_list(self):
        from arkitekton import schema_validator
        cfg = advisor.config.load()
        cfg["job"]["worker_allowed_tools"] = "Bash(ls)"
        self.assertTrue(any("worker_allowed_tools" in e for e in schema_validator.validate(cfg)))


    def test_task_cwd_becomes_worker_cwd_and_work_dir(self):
        here = tempfile.mkdtemp()
        cfg = advisor.config.load()
        args = make_args(EASY); args.plan_only = False
        tasks = [dict(TASKS[0], cwd=here)]
        with mock.patch.object(advisor.config, "load", return_value=cfg), \
             mock.patch.object(advisor.orchestrator, "_find_real_claude", return_value="claude"), \
             mock.patch.object(advisor.orchestrator, "decompose", return_value=tasks), \
             mock.patch.object(advisor.runner, "run", return_value=(1, 0, 0)) as run, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            advisor.run_job(args)
        self.assertEqual(run.call_args.args[0][0].cwd, str(Path(here).resolve()))
        extra = run.call_args.kwargs["extra_args"]
        self.assertIn(str(Path(here).resolve()), extra)


if __name__ == "__main__":
    unittest.main()
