"""Write mode for jobs: one git worktree per task, a file-set check and a merge gate.

A write-mode worker edits files in its own worktree on branch ark/<task-id>. Its commits reach
the job's branch only when the full test suite passes on them. Everything else stays in the
worktree and is reported.
"""

import fnmatch
import json
import re
import subprocess
import threading
from pathlib import Path

WORKTREES = ".arkitekton/worktrees"
BRANCH_PREFIX = "ark/"
QUESTIONS_FILE = "QUESTIONS.md"
MAX_ROUNDS = 5

_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# One merge at a time: the gate tests a branch on top of the current HEAD, then moves HEAD.
_MERGE_LOCK = threading.Lock()


class WriteModeError(Exception):
    pass


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)


def _last_line(text):
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return lines[-1].strip() if lines else ""


def check_ready(folder, test_command, timeout=1800):
    """Return the repository root for a write-mode job in folder, or raise WriteModeError."""
    if not str(test_command).strip():
        raise WriteModeError("write mode needs a test command: set job.test_command or pass --test-command")
    top = _git(folder, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise WriteModeError(f"write mode needs a git repository, and {folder} is not in one")
    repo = Path(top.stdout.strip())
    if _git(repo, "rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
        raise WriteModeError("write mode needs at least one commit to branch from")
    if _git(repo, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise WriteModeError("commit or stash your changes first: merged work must land on a clean checkout")
    try:
        start = subprocess.run(test_command, shell=True, cwd=str(repo), capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise WriteModeError(f"the test command ran longer than {timeout}s before any change")
    if start.returncode != 0:
        # The gate wants the full suite green, so from a red start no branch could ever merge.
        raise WriteModeError(f"the test command fails before any change (exit {start.returncode}). "
                             "The merge gate needs a green start")
    _ignore_worktrees(repo)
    return repo


def _ignore_worktrees(repo):
    """Keep the worktree folder out of git status without a change to the tracked .gitignore."""
    common = Path(_git(repo, "rev-parse", "--git-common-dir").stdout.strip())
    exclude = (common if common.is_absolute() else repo / common) / "info" / "exclude"
    line = "/.arkitekton/"
    text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if line not in text.splitlines():
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(text + ("" if not text or text.endswith("\n") else "\n") + line + "\n",
                           encoding="utf-8")


def _norm(entry):
    entry = str(entry).strip()
    while entry.startswith("./"):
        entry = entry[2:]
    return entry.rstrip("/")


def covers(entry, path):
    """True when a file-set entry (a file, a folder or a glob) covers the repo-relative path."""
    entry, path = _norm(entry), _norm(path)
    return path == entry or path.startswith(entry + "/") or fnmatch.fnmatchcase(path, entry)


def _bad_entry(entry):
    parts = Path(_norm(entry)).parts
    return (not parts or Path(str(entry).strip()).is_absolute() or ".." in parts
            or parts[0] in (".git", ".arkitekton"))


def _ancestors(tasks):
    """Map each task id to every id it waits for, directly or through another task."""
    direct = {t.id: set(t.depends_on) for t in tasks}
    seen = {}

    def walk(tid, trail=()):
        if tid in seen:
            return seen[tid]
        found = set()
        for dep in direct.get(tid, ()):
            if dep not in trail:
                found |= {dep} | walk(dep, trail + (tid,))
        seen[tid] = found
        return found

    return {t.id: walk(t.id) for t in tasks}


def check_plan(tasks):
    """Return one line for each reason the plan cannot run in write mode. Empty means it can.

    Two tasks may share a file only when one waits for the other: they then never run at the
    same time, and the later one starts from the merged work of the earlier one.
    """
    problems = []
    for t in tasks:
        ws = t.workspace
        if not _SAFE_ID.fullmatch(t.id):
            problems.append(f"task {t.id!r}: the id must use letters, digits, '.', '_' or '-' only")
            continue
        if not ws.files:
            problems.append(f"task {t.id}: the planner declared no files for it")
        for entry in ws.files:
            if _bad_entry(entry):
                problems.append(f"task {t.id}: '{entry}' is not a path inside the repository")
        leftover = ws.leftover()
        if leftover:
            problems.append(f"task {t.id}: {leftover}")
    waits = _ancestors(tasks)
    for i, a in enumerate(tasks):
        for b in tasks[i + 1:]:
            if a.id in waits[b.id] or b.id in waits[a.id]:
                continue
            shared = sorted({_norm(x) for x in a.workspace.files for y in b.workspace.files
                             if covers(x, y) or covers(y, x)})
            if shared:
                problems.append(f"tasks {a.id} and {b.id} both declare {', '.join(shared)}")
    return problems


def allowed_tools(read_only, test_command, lint_commands):
    """The --allowedTools list for a write-mode worker: edit files, test, lint, commit."""
    tools = ["Edit", "Write", *read_only, "Bash(git diff)", "Bash(git add *)", "Bash(git commit *)"]
    for command in [test_command, *lint_commands]:
        command = str(command).strip()
        if command:
            tools += [f"Bash({command})", f"Bash({command} *)"]
    return list(dict.fromkeys(tools))


def project_bash_rules(repo):
    """Bash allow rules in the project's .claude/settings.json. Workers get these on top of the
    write-mode tool list, so a broad one (an interpreter, say) can write outside the worktree."""
    try:
        settings = json.loads((Path(repo) / ".claude" / "settings.json").read_text(encoding="utf-8"))
        allow = settings.get("permissions", {}).get("allow", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [str(rule) for rule in allow if str(rule).startswith("Bash(")]


def worker_rules(workspace, test_command):
    """Text added to a write-mode task prompt: where the worker is and how it must finish."""
    return f"""

Write-mode rules (added by arkitekton):
- You are in your own git worktree on branch {workspace.branch}. Work in this folder only.
- Change only these files or folders: {', '.join(workspace.files)}. An edit outside this folder is refused.
- Work in rounds: edit, run the full test suite with `{test_command}`, fix what fails. At most {MAX_ROUNDS} rounds.
- When every test passes: `git add` each file you changed or created, then `git commit -m "<what changed>"`. Do not push.
- If tests still fail after round {MAX_ROUNDS}, stop and make your last line: BLOCKED: tests still fail after {MAX_ROUNDS} rounds
- Never ask a question. Write an open question to {QUESTIONS_FILE} in this folder, do not `git add` that file, and go on with the most reasonable choice.
"""


class Worktree:
    """The worktree of one task. The runner calls open() before the worker and close() after it."""

    def __init__(self, repo, task_id, files, test_command, timeout):
        self.repo = Path(repo)
        self.files = [str(f) for f in files]
        self.test_command = test_command
        self.timeout = timeout
        self.path = self.repo / WORKTREES / task_id
        self.branch = BRANCH_PREFIX + task_id
        self.base = ""
        self.note = ""
        self.questions = ""

    @property
    def env(self):
        return {"ARKITEKTON_WORKTREE": str(self.path)}

    def leftover(self):
        """A reason when an earlier job left this task's worktree or branch behind, else ""."""
        has_branch = _git(self.repo, "rev-parse", "--verify", "--quiet",
                          f"refs/heads/{self.branch}").returncode == 0
        if not (self.path.exists() or has_branch):
            return ""
        return (f"an earlier job left branch {self.branch} or {self.path}. Merge or discard it: "
                f"git worktree remove --force {self.path}; git branch -D {self.branch}")

    def open(self):
        with _MERGE_LOCK:
            leftover = self.leftover()
            if leftover:
                raise WriteModeError(leftover)
            # Branch from HEAD at launch, not at job start: the work of finished tasks is in it.
            self.base = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            added = _git(self.repo, "worktree", "add", "-b", self.branch, str(self.path), self.base)
            if added.returncode != 0:
                raise WriteModeError(f"git worktree add failed: {_last_line(added.stderr)}")

    def collect_questions(self):
        """Move the worker's open questions out of the worktree, so they are never merged."""
        path = self.path / QUESTIONS_FILE
        if path.is_file() and _git(self.path, "ls-files", "--error-unmatch", QUESTIONS_FILE).returncode != 0:
            self.questions = path.read_text(encoding="utf-8", errors="replace")
            path.unlink()

    def close(self):
        """The merge gate. Merge the task's commits when the tests pass on them.

        Returns "" when the branch was merged or had nothing to merge. Otherwise returns the
        reason, and the worktree and branch stay for the user to look at.
        """
        self.collect_questions()
        wt = self.path
        if _git(wt, "ls-files", "--error-unmatch", QUESTIONS_FILE).returncode == 0:
            return self._keep(f"{QUESTIONS_FILE} was committed")
        if _git(wt, "status", "--porcelain", "--untracked-files=no").stdout.strip():
            return self._keep("the worker left uncommitted changes")
        untracked = _git(wt, "ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0")
        forgotten = [f for f in untracked if f and any(covers(e, f) for e in self.files)]
        if forgotten:
            return self._keep("the worker did not commit " + ", ".join(forgotten))
        changed = [f for f in _git(wt, "diff", "--name-only", "-z", f"{self.base}..HEAD").stdout.split("\0") if f]
        if not changed:
            self._remove()
            self.note = "no changes"
            return ""
        outside = [f for f in changed if not any(covers(e, f) for e in self.files)]
        if outside:
            return self._keep("changed files outside its declared set: " + ", ".join(outside))
        with _MERGE_LOCK:
            head = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
            if head != self.base and _git(wt, "merge", "--no-edit", head).returncode != 0:
                _git(wt, "merge", "--abort")
                return self._keep("conflict with work merged earlier in this job")
            # Untracked leftovers could make the tests pass here and fail after the merge.
            _git(wt, "clean", "-fdq")
            try:
                tests = subprocess.run(self.test_command, shell=True, cwd=str(wt),
                                       capture_output=True, text=True, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                return self._keep(f"tests ran longer than {self.timeout}s")
            if tests.returncode != 0:
                tail = "\n".join((tests.stdout + tests.stderr).strip().splitlines()[-15:])
                return self._keep(f"tests fail (exit {tests.returncode})", tail)
            merged = _git(self.repo, "merge", "--ff-only", self.branch)
            if merged.returncode != 0:
                return self._keep(f"merge refused: {_last_line(merged.stderr)}")
            self._remove()
            self.note = "merged"
        return ""

    def _keep(self, reason, detail=""):
        self.note = f"NOT merged: {reason}"
        return f"{self.note}\n{detail}".strip()

    def _remove(self):
        _git(self.repo, "worktree", "remove", "--force", str(self.path))
        _git(self.repo, "branch", "-D", self.branch)
