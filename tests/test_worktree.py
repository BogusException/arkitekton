import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from arkitekton import advisor, orchestrator, runner, worktree

GUARD = Path(runner.__file__).resolve().parent / "hooks" / "worktree-guard.sh"
# Passes only when ok.txt holds "good", so a test decides the gate result through one file.
TEST_COMMAND = f'{sys.executable} -c "import sys; sys.exit(open(\'ok.txt\').read().strip() != \'good\')"'


def git(cwd, *args):
    done = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def make_repo():
    repo = Path(tempfile.mkdtemp()).resolve()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    (repo / "ok.txt").write_text("good\n")
    (repo / "a.txt").write_text("a\n")
    (repo / "b.txt").write_text("b\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "start")
    return repo


def make_task(repo, tid, files, deps=()):
    return runner.Task(id=tid, title=f"t{tid}", prompt="p", depends_on=list(deps),
                       workspace=worktree.Worktree(repo, tid, files, TEST_COMMAND, 60))


def commit(ws, name, text):
    path = ws.path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(ws.path, "add", name)
    git(ws.path, "commit", "-q", "-m", f"change {name}")


class OverlapTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()

    def test_two_tasks_with_the_same_file_are_refused(self):
        tasks = [make_task(self.repo, "1", ["a.txt"]), make_task(self.repo, "2", ["./a.txt", "b.txt"])]
        problems = worktree.check_plan(tasks)
        self.assertEqual(problems, ["tasks 1 and 2 both declare a.txt"])

    def test_a_folder_overlaps_a_file_inside_it(self):
        tasks = [make_task(self.repo, "1", ["src/"]), make_task(self.repo, "2", ["src/app.py"])]
        self.assertEqual(len(worktree.check_plan(tasks)), 1)

    def test_a_glob_overlaps_a_file_it_matches(self):
        tasks = [make_task(self.repo, "1", ["tests/test_*.py"]), make_task(self.repo, "2", ["tests/test_a.py"])]
        self.assertEqual(len(worktree.check_plan(tasks)), 1)

    def test_separate_files_pass(self):
        tasks = [make_task(self.repo, "1", ["a.txt"]), make_task(self.repo, "2", ["b.txt"])]
        self.assertEqual(worktree.check_plan(tasks), [])

    def test_a_shared_file_is_allowed_when_one_task_waits_for_the_other(self):
        tasks = [make_task(self.repo, "1", ["a.txt"]),
                 make_task(self.repo, "2", ["b.txt"], deps=["1"]),
                 make_task(self.repo, "3", ["a.txt"], deps=["2"])]
        self.assertEqual(worktree.check_plan(tasks), [])

    def test_no_files_bad_paths_and_bad_ids_are_refused(self):
        tasks = [make_task(self.repo, "1", []),
                 make_task(self.repo, "2", ["../other/x.py"]),
                 make_task(self.repo, "3", ["/etc/passwd"]),
                 make_task(self.repo, "4", [".git/config"]),
                 make_task(self.repo, "a/b", ["c.txt"])]
        problems = "\n".join(worktree.check_plan(tasks))
        self.assertIn("task 1: the planner declared no files", problems)
        self.assertIn("'../other/x.py' is not a path inside the repository", problems)
        self.assertIn("'/etc/passwd' is not a path inside the repository", problems)
        self.assertIn("'.git/config' is not a path inside the repository", problems)
        self.assertIn("task 'a/b': the id must use", problems)

    def test_a_leftover_branch_is_refused(self):
        git(self.repo, "branch", "ark/1")
        problems = worktree.check_plan([make_task(self.repo, "1", ["a.txt"])])
        self.assertIn("an earlier job left branch ark/1", problems[0])


class RunJobRefusalTest(unittest.TestCase):
    def test_overlap_starts_no_worker(self):
        repo = make_repo()
        plan = orchestrator.Plan([
            {"id": "1", "title": "one", "prompt": "p", "model": "haiku", "depends_on": [], "files": ["a.txt"]},
            {"id": "2", "title": "two", "prompt": "p", "model": "haiku", "depends_on": [], "files": ["a.txt"]},
        ])
        args = argparse.Namespace(job=["fix"], write=True, test_command=TEST_COMMAND, no_questions=True)
        stderr = io.StringIO()
        old_cwd = os.getcwd()
        os.chdir(repo)
        try:
            with mock.patch.object(orchestrator, "decompose", return_value=plan) as decompose, \
                 mock.patch.object(runner, "run") as run, contextlib.redirect_stderr(stderr):
                code = advisor.run_job(args)
        finally:
            os.chdir(old_cwd)
        self.assertEqual(code, 1)
        run.assert_not_called()
        self.assertTrue(decompose.call_args.kwargs["write_mode"])
        self.assertIn("tasks 1 and 2 both declare a.txt", stderr.getvalue())

    def test_write_mode_needs_a_test_command_and_a_repo(self):
        with self.assertRaises(worktree.WriteModeError):
            worktree.check_ready(make_repo(), "")
        with self.assertRaises(worktree.WriteModeError):
            worktree.check_ready(tempfile.mkdtemp(), TEST_COMMAND)

    def test_tracked_changes_in_the_checkout_are_refused(self):
        repo = make_repo()
        (repo / "a.txt").write_text("edited\n")
        with self.assertRaises(worktree.WriteModeError):
            worktree.check_ready(repo, TEST_COMMAND)

    def test_a_red_start_is_refused(self):
        repo = make_repo()
        (repo / "ok.txt").write_text("bad\n")
        git(repo, "commit", "-q", "-am", "break the tests")
        with self.assertRaisesRegex(worktree.WriteModeError, "fails before any change"):
            worktree.check_ready(repo, TEST_COMMAND)

    def test_ready_repo_hides_the_worktree_folder_from_git_status(self):
        repo = make_repo()
        self.assertEqual(worktree.check_ready(repo, TEST_COMMAND), repo)
        (repo / ".arkitekton").mkdir()
        (repo / ".arkitekton" / "x").write_text("x")
        self.assertEqual(git(repo, "status", "--porcelain"), "")


class PathBlockTest(unittest.TestCase):
    def _guard(self, file_path, root, cwd=None):
        request = {"tool_name": "Edit", "cwd": cwd or root, "tool_input": {"file_path": file_path}}
        return subprocess.run(["bash", str(GUARD)], input=json.dumps(request), capture_output=True,
                              text=True, env={**os.environ, "ARKITEKTON_WORKTREE": root})

    def setUp(self):
        self.root = str(Path(tempfile.mkdtemp()).resolve())
        self.outside = str(Path(tempfile.mkdtemp()).resolve())

    def test_edit_inside_the_worktree_is_allowed(self):
        self.assertEqual(self._guard(f"{self.root}/src/app.py", self.root).returncode, 0)
        self.assertEqual(self._guard("src/app.py", self.root).returncode, 0)

    def test_edit_outside_the_worktree_is_refused(self):
        done = self._guard(f"{self.outside}/app.py", self.root)
        self.assertEqual(done.returncode, 2)
        self.assertIn("outside your worktree", done.stderr)

    def test_dot_dot_and_symlink_escapes_are_refused(self):
        self.assertEqual(self._guard("../escape.py", self.root).returncode, 2)
        os.symlink(self.outside, f"{self.root}/link")
        self.assertEqual(self._guard(f"{self.root}/link/app.py", self.root).returncode, 2)

    def test_a_sibling_folder_with_the_same_prefix_is_refused(self):
        self.assertEqual(self._guard(f"{self.root}-other/app.py", self.root).returncode, 2)

    def test_unreadable_request_is_refused(self):
        done = subprocess.run(["bash", str(GUARD)], input="not json", capture_output=True, text=True,
                              env={**os.environ, "ARKITEKTON_WORKTREE": self.root})
        self.assertEqual(done.returncode, 2)

    def test_no_worktree_set_means_no_check(self):
        env = {k: v for k, v in os.environ.items() if k != "ARKITEKTON_WORKTREE"}
        done = subprocess.run(["bash", str(GUARD)], input="{}", capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0)

    def test_write_mode_workers_get_the_guard_hook(self):
        settings = json.loads(runner.lean_args(guard=True)[-1])
        guard = settings["hooks"]["PreToolUse"][0]
        self.assertIn("Edit", guard["matcher"])
        self.assertTrue(guard["hooks"][0]["command"].endswith("worktree-guard.sh"))
        self.assertNotIn("PreToolUse", json.loads(runner.lean_args()[-1])["hooks"])

    def test_write_mode_workers_are_denied_push_and_web_tools(self):
        for args in (runner.lean_args(guard=True), runner.guard_args()):
            deny = json.loads(args[-1])["permissions"]["deny"]
            for rule in ("Bash(git push)", "Bash(git push *)", "WebFetch", "WebSearch"):
                self.assertIn(rule, deny)
        self.assertNotIn("permissions", json.loads(runner.lean_args()[-1]))

    def test_project_bash_allow_rules_are_found_for_the_warning(self):
        repo = Path(tempfile.mkdtemp())
        self.assertEqual(worktree.project_bash_rules(repo), [])
        (repo / ".claude").mkdir()
        (repo / ".claude" / "settings.json").write_text(
            json.dumps({"permissions": {"allow": ["Bash(python3 *)", "Read(src/**)"]}}))
        self.assertEqual(worktree.project_bash_rules(repo), ["Bash(python3 *)"])


class MergeGateTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()
        self.start = git(self.repo, "rev-parse", "HEAD")

    def _open(self, tid, files):
        ws = worktree.Worktree(self.repo, tid, files, TEST_COMMAND, 60)
        ws.open()
        return ws

    def test_green_branch_is_merged_and_cleaned_up(self):
        ws = self._open("1", ["a.txt"])
        commit(ws, "a.txt", "fixed\n")
        self.assertEqual(ws.close(), "")
        self.assertEqual(ws.note, "merged")
        self.assertEqual((self.repo / "a.txt").read_text(), "fixed\n")
        self.assertFalse(ws.path.exists())
        self.assertEqual(git(self.repo, "branch", "--list", "ark/1"), "")

    def test_red_branch_is_not_merged_and_is_kept(self):
        ws = self._open("1", ["a.txt", "ok.txt"])
        commit(ws, "a.txt", "fixed\n")
        commit(ws, "ok.txt", "bad\n")
        reason = ws.close()
        self.assertIn("NOT merged: tests fail (exit 1)", reason)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.start)
        self.assertTrue(ws.path.exists())
        self.assertEqual(git(self.repo, "branch", "--list", "ark/1"), "+ ark/1")

    def test_only_green_branches_of_three_reach_the_job_branch(self):
        results = {}
        for tid, name, ok in (("1", "a.txt", True), ("2", "b.txt", True), ("3", "c/new.txt", False)):
            ws = self._open(tid, [name, "ok.txt"] if not ok else [name])
            commit(ws, name, f"work {tid}\n")
            if not ok:
                commit(ws, "ok.txt", "bad\n")
            results[tid] = ws
        notes = {tid: (ws.close(), ws.note)[1] for tid, ws in results.items()}
        self.assertEqual(notes["1"], "merged")
        self.assertEqual(notes["2"], "merged")
        self.assertTrue(notes["3"].startswith("NOT merged: tests fail"))
        self.assertEqual((self.repo / "a.txt").read_text(), "work 1\n")
        self.assertEqual((self.repo / "b.txt").read_text(), "work 2\n")
        self.assertFalse((self.repo / "c").exists())
        self.assertEqual((self.repo / "ok.txt").read_text(), "good\n")

    def test_tests_run_on_the_branch_joined_with_merged_work(self):
        first = self._open("1", ["ok.txt"])
        second = self._open("2", ["b.txt"])
        commit(first, "ok.txt", "good\n# note\n")
        commit(second, "b.txt", "fixed\n")
        self.assertIn("tests fail", first.close())
        commit(first, "ok.txt", "good\n")
        self.assertEqual(first.close(), "")
        self.assertEqual(second.close(), "")
        self.assertEqual((self.repo / "b.txt").read_text(), "fixed\n")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_change_outside_the_declared_files_is_not_merged(self):
        ws = self._open("1", ["a.txt"])
        commit(ws, "b.txt", "sneaky\n")
        self.assertIn("changed files outside its declared set: b.txt", ws.close())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.start)

    def test_uncommitted_and_forgotten_files_are_not_merged(self):
        ws = self._open("1", ["a.txt", "new.txt"])
        (ws.path / "a.txt").write_text("edited, not committed\n")
        self.assertIn("uncommitted changes", ws.close())
        git(ws.path, "checkout", "a.txt")
        (ws.path / "new.txt").write_text("never added\n")
        self.assertIn("did not commit new.txt", ws.close())
        self.assertTrue((ws.path / "new.txt").exists())

    def test_untracked_leftovers_do_not_help_the_tests_pass(self):
        needs_helper = f'{sys.executable} -c "import os, sys; sys.exit(not os.path.exists(\'helper.txt\'))"'
        ws = worktree.Worktree(self.repo, "1", ["a.txt"], needs_helper, 60)
        ws.open()
        commit(ws, "a.txt", "fixed\n")
        (ws.path / "helper.txt").write_text("not committed, and not in the declared files\n")
        self.assertIn("tests fail", ws.close())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.start)

    def test_questions_are_collected_and_never_merged(self):
        ws = self._open("1", ["a.txt"])
        commit(ws, "a.txt", "fixed\n")
        (ws.path / "QUESTIONS.md").write_text("Which format?\n")
        self.assertEqual(ws.close(), "")
        self.assertEqual(ws.questions, "Which format?\n")
        self.assertFalse((self.repo / "QUESTIONS.md").exists())

    def test_committed_questions_file_blocks_the_merge(self):
        ws = self._open("1", ["a.txt", "QUESTIONS.md"])
        commit(ws, "QUESTIONS.md", "Which format?\n")
        self.assertIn("QUESTIONS.md was committed", ws.close())

    def test_no_commit_means_nothing_to_merge(self):
        ws = self._open("1", ["a.txt"])
        self.assertEqual(ws.close(), "")
        self.assertEqual(ws.note, "no changes")
        self.assertFalse(ws.path.exists())

    def test_a_dependent_task_starts_from_the_merged_work(self):
        first = self._open("1", ["a.txt"])
        commit(first, "a.txt", "fixed\n")
        self.assertEqual(first.close(), "")
        second = self._open("2", ["a.txt"])
        self.assertEqual((second.path / "a.txt").read_text(), "fixed\n")


class WorkerGateTest(unittest.TestCase):
    """The runner opens the worktree, starts the worker in it and holds the status for the gate."""

    def _run_worker(self, repo, gate_ok):
        task = make_task(repo, "1", ["a.txt", "ok.txt"])
        seen = {}

        real_popen = subprocess.Popen

        def fake_popen(cmd, **kwargs):
            if cmd[0] != "/usr/bin/claude":
                return real_popen(cmd, **kwargs)
            seen["cwd"], seen["env"] = kwargs["cwd"], kwargs["env"]
            commit(task.workspace, "a.txt", "fixed\n")
            if not gate_ok:
                commit(task.workspace, "ok.txt", "bad\n")
            proc = mock.Mock(returncode=0)
            proc.communicate.return_value = ("done", "")
            return proc

        with mock.patch("arkitekton.runner.subprocess.Popen", side_effect=fake_popen):
            runner._worker(task, "/usr/bin/claude", 5, 3, str(repo), tempfile.mkdtemp(), threading.Event())
        return task, seen

    def test_worker_runs_in_its_worktree_and_green_work_is_merged(self):
        repo = make_repo()
        task, seen = self._run_worker(repo, gate_ok=True)
        self.assertEqual(seen["cwd"], str(repo / ".arkitekton" / "worktrees" / "1"))
        self.assertEqual(seen["env"]["ARKITEKTON_WORKTREE"], seen["cwd"])
        self.assertEqual(task.status, runner.Status.COMPLETE)
        self.assertEqual((repo / "a.txt").read_text(), "fixed\n")

    def test_failed_gate_makes_the_task_an_error(self):
        repo = make_repo()
        task, _seen = self._run_worker(repo, gate_ok=False)
        self.assertEqual(task.status, runner.Status.ERROR)
        self.assertIn("NOT merged: tests fail", task.error)
        self.assertEqual((repo / "a.txt").read_text(), "a\n")

    def test_leftover_worktree_stops_the_worker_before_it_starts(self):
        repo = make_repo()
        git(repo, "branch", "ark/1")
        task = make_task(repo, "1", ["a.txt"])
        with mock.patch.object(runner, "subprocess") as worker_subprocess:
            runner._worker(task, "/usr/bin/claude", 5, 3, str(repo), tempfile.mkdtemp(), threading.Event())
        worker_subprocess.Popen.assert_not_called()
        self.assertEqual(task.status, runner.Status.ERROR)
        self.assertIn("an earlier job left branch ark/1", task.error)


class WriteProfileTest(unittest.TestCase):
    def test_profile_has_edit_tests_and_commit_but_no_push(self):
        tools = worktree.allowed_tools(["Bash(git status)"], "python -m pytest", ["ruff check ."])
        for tool in ("Edit", "Write", "Bash(git status)", "Bash(git add *)", "Bash(git commit *)",
                     "Bash(python -m pytest)", "Bash(python -m pytest *)", "Bash(ruff check .)"):
            self.assertIn(tool, tools)
        self.assertFalse([t for t in tools if "push" in t or "-C" in t or "curl" in t])

    def test_planner_is_told_to_declare_files_only_in_write_mode(self):
        prompts = []

        def fake_run(cmd, **kwargs):
            prompts.append(cmd[-1])
            return mock.Mock(returncode=0, stderr="",
                             stdout='[{"id": "1", "prompt": "p", "files": ["a.py", ""]}]')

        with mock.patch("arkitekton.orchestrator.subprocess.run", side_effect=fake_run):
            plan = orchestrator.decompose("job", real_claude="claude", write_mode=True)
            orchestrator.decompose("job", real_claude="claude")
        self.assertEqual(plan[0]["files"], ["a.py"])
        self.assertIn('"files" field', prompts[0])
        self.assertNotIn('"files" field', prompts[1])


if __name__ == "__main__":
    unittest.main()
