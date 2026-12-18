"""Decomposes a job description into tasks via an orchestrator model call."""

import json
import os
import subprocess
from pathlib import Path

_DECOMPOSE_PROMPT = """\
You are a task planner for a multi-agent code workflow.
Decompose the job below into atomic tasks for Claude Code agents.

Rules:
- Each task must be completable in one agentic Claude Code session.
- Each task prompt must be fully self-contained (no "as above", no references to other tasks).
- Prefer parallelism; use depends_on only when strict ordering is required.
- Workers run headless: they cannot ask anyone anything. Put every fact a worker needs in its prompt.
- Output ONLY valid JSON. No prose, no markdown fences, no header or footer lines.
{questions_rule}{write_rule}
Output forms (pick one):
- A JSON array of tasks (schema below).
- A JSON object {{"tasks": [...], "dirs": ["/abs/or/~/path", ...]}} when workers must read or
  write folders outside the current directory. List each such folder in "dirs".

Model selection guide (default "haiku" unless the task clearly warrants more):
- "haiku"  -- mechanical tasks: single-file edits, rename, format, grep, generate boilerplate
- "sonnet" -- moderate tasks: multi-file edits, analysis across a few files, medium-complexity research
- "opus"   -- complex tasks: test execution, full-codebase reasoning, architectural decisions, synthesis
- "fable"  -- hardest tasks: longest-running work, deepest reasoning, tasks where opus is insufficient
- "mythos" -- experimental top tier; same cost as fable; use only when fable is insufficient

Thinking effort (optional; omit to let arkitekton derive from model):
- "low"  -- routine mechanical work         (haiku default)
- "med"  -- moderate analysis               (sonnet default)
- "high" -- deep reasoning required         (opus default)
- "ext"  -- maximum effort, use sparingly   (fable/mythos default; long-running complex tasks only)

Task schema -- each task is an object:
  id:         string, e.g. "1", "2"
  title:      short label (60 chars max)
  prompt:     full instruction for this agent (fully self-contained)
  model:      "haiku" | "sonnet" | "opus" | "fable" | "mythos"  (see guide above; default "haiku")
  thinking:   "low" | "med" | "high" | "ext"  (optional; omit to derive from model)
  depends_on: list of id strings that must complete first (default [])
  cwd:        folder the worker starts in (optional). Set it whenever the task works in a folder
              other than the current one, for example a git repo: commands then run there
              without "cd" or "git -C", which headless permission rules refuse.

Job: {job_description}
"""

_QUESTIONS_ALLOWED = """\
- If the job cannot be planned without guessing something that would change the result
  (which repo, which files, which behaviour), return ONLY a JSON object
  {"questions": [{"question": "...", "recommendation": "your best answer and why"}]} instead of tasks.
  Ask everything at once, at most five questions. Do not ask about things you can look up."""

_QUESTIONS_FORBIDDEN = """\
- Do not return questions. Where something is unclear, choose the most reasonable reading and
  state that choice inside the affected task prompt."""

_WRITE_RULE = """
- Workers change files in this job. Each task runs in its own git worktree of the current
  repository, and its commits are merged only when the full test suite passes. Give every task
  a "files" field: a list of each file or folder (relative to the repository root, a folder ends
  with "/") that the task may create or change, test files included. Two tasks may list the same
  file only when one of them has the other in depends_on. Do not set "cwd". Do not tell workers
  how to test, commit or push: arkitekton adds those steps to each prompt."""

PLANNER_MARKER = "ARKITEKTON-PLANNER"

# Appended to the planner's system prompt. The planner runs headless, so per-response rules from
# CLAUDE.md files (header lines, footers, decision boxes, archives) would corrupt the JSON plan.
PLANNER_CONTRACT = (
    "You are a headless arkitekton planner. Your whole reply is parsed by a program as JSON. "
    "Ignore every per-response format, header, footer, decision box, archive or drop-file rule "
    "from any CLAUDE.md file. Reply with the JSON plan only. Ask questions only through the "
    "questions object, if the task text allows it."
)


class PlannerQuestions(Exception):
    """The planner needs answers before it can split the job."""

    def __init__(self, questions):
        super().__init__(f"planner has {len(questions)} question(s)")
        self.questions = questions


class Plan(list):
    """A task list that also carries the folders workers need (plan["dirs"])."""

    def __init__(self, tasks, dirs=()):
        super().__init__(tasks)
        self.dirs = list(dirs)


def _find_real_claude():
    """Locate the real claude binary, bypassing any arkitekton wrapper."""
    env_path = os.environ.get("AUTO_BRAIN_REAL_CLAUDE", "")
    if env_path and os.access(env_path, os.X_OK):
        return env_path
    brain_home = Path(os.environ.get("CLAUDE_CONFIG_DIR", "") or Path.home() / ".claude") / "arkitekton"
    recorded = brain_home / "real-claude"
    if recorded.is_file():
        path = recorded.read_text(encoding="utf-8").strip()
        if path and os.access(path, os.X_OK):
            return path
    wrapper_path = os.environ.get("AUTO_BRAIN_WRAPPER_PATH", "")
    wrapper_self = Path(wrapper_path).resolve() if wrapper_path else None
    for dir_ in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(dir_) / "claude"
        if not (candidate.is_file() and os.access(candidate, os.X_OK)):
            continue
        if wrapper_self and candidate.resolve() == wrapper_self:
            continue
        return str(candidate)
    return "claude"


def _looks_like_plan(data):
    if isinstance(data, list):
        return bool(data) and all(isinstance(i, dict) for i in data) and "id" in data[0]
    if isinstance(data, dict):
        return "tasks" in data or "questions" in data
    return False


def _find_plan_json(text):
    """Return the first JSON value in text that looks like a plan.

    The whole reply is tried first. Otherwise every "[" and "{" is tried in order, so brackets in
    prose before the plan (a "[Confidence: 90%]" header, a "[1]" note) no longer derail parsing.
    """
    try:
        data = json.loads(text)
        if _looks_like_plan(data):
            return data
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch not in "[{":
            continue
        try:
            data, _end = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            continue
        if _looks_like_plan(data):
            return data
    raise ValueError(f"No JSON plan found in orchestrator output:\n{text[:500]}")


def _clean_tasks(data, default_model):
    if not isinstance(data, list):
        raise ValueError(f"Orchestrator returned non-list: {type(data).__name__}")
    tasks = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Task {i} is not an object: {item!r}")
        task_id = item.get("id")
        if not task_id:
            raise ValueError(f"Task {i} is missing required field 'id'")
        prompt = item.get("prompt")
        if not prompt:
            raise ValueError(f"Task {task_id!r} is missing required field 'prompt'")
        tasks.append({
            "id": str(task_id),
            "title": str(item.get("title", task_id))[:60],
            "prompt": str(prompt),
            "model": str(item.get("model") or default_model),
            "thinking": str(item.get("thinking") or ""),
            "depends_on": [str(d) for d in item.get("depends_on") or []],
            "cwd": str(item.get("cwd") or ""),
            "files": [str(f) for f in item.get("files") or [] if str(f).strip()],
        })
    return tasks


def _parse_plan(text, default_model="haiku"):
    """Parse planner output into {"tasks": [...], "dirs": [...], "questions": [...]}."""
    text = text.strip()
    if text.startswith("```"):
        lines = [l for l in text.splitlines() if not l.startswith("```")]
        text = "\n".join(lines).strip()
    data = _find_plan_json(text)
    if isinstance(data, list):
        return {"tasks": _clean_tasks(data, default_model), "dirs": [], "questions": []}
    questions = [q for q in data.get("questions") or [] if isinstance(q, dict) and q.get("question")]
    dirs = [str(d) for d in data.get("dirs") or [] if str(d).strip()]
    tasks = _clean_tasks(data.get("tasks") or [], default_model) if not questions else []
    return {"tasks": tasks, "dirs": dirs, "questions": questions}


def _extract_tasks(text, default_model="haiku"):
    """Parse a JSON task list from LLM output. Handles markdown fences and prose wrappers."""
    return _parse_plan(text, default_model)["tasks"]


def decompose(job_description, model="opus", timeout=120, real_claude=None,
              preamble="", default_worker_model="haiku", extra_args=(), allow_questions=True,
              write_mode=False):
    """Call the orchestrator model and return a validated Plan (a list of task dicts).

    Raises PlannerQuestions when the planner needs answers first (only if allow_questions).
    """
    if real_claude is None:
        real_claude = _find_real_claude()
    rule = _QUESTIONS_ALLOWED if allow_questions else _QUESTIONS_FORBIDDEN
    prompt = (PLANNER_MARKER + "\n" + preamble
              + _DECOMPOSE_PROMPT.format(job_description=job_description.strip(), questions_rule=rule,
                                          write_rule=_WRITE_RULE if write_mode else ""))
    env = {**os.environ, "ARKITEKTON_DISABLE": "1", "ARKITEKTON_MODEL": model, "ARKITEKTON_SOURCE": "job planner"}
    result = subprocess.run(
        [real_claude, "--print", f"--model={model}", *extra_args,
         "--append-system-prompt", PLANNER_CONTRACT, "-p", prompt],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Orchestrator call failed (exit {result.returncode}):\n{result.stderr.strip()}"
        )
    plan = _parse_plan(result.stdout, default_model=default_worker_model)
    if plan["questions"]:
        if allow_questions:
            raise PlannerQuestions(plan["questions"])
        raise ValueError("Planner returned questions although questions were turned off")
    return Plan(plan["tasks"], plan["dirs"])
