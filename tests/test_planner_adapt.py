import argparse
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architekton import advisor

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


if __name__ == "__main__":
    unittest.main()
