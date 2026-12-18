"""arkitekton CLI: classify, session-start, toggle, status, warn, session-end, report, run."""

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

from arkitekton import classifier, config, doctor, fingerprint, journal, orchestrator, proof, runner, worktree
from arkitekton.version import display_version


def run_classify(args):
    text = args.text if args.text is not None else sys.stdin.read()
    print(json.dumps(classifier.classify(text, config.load())))
    return 0


def run_session_start(args):
    """Print "model<TAB>source<TAB>baseline<TAB>baseline source" for the wrapper, or nothing.

    The baseline is read here, at launch, because /model can change settings.json mid-session.
    """
    cfg = config.load()
    if not config.is_enabled(cfg) or cfg["mode"] == "advisory":
        return 0
    model, source = config.resolve_model()
    baseline, baseline_source = journal._baseline_choice(use_env=False)
    print(f"{model}\t{source}\t{baseline}\t{baseline_source}")
    return 0


def run_toggle(args):
    if args.state is None:
        should_enable = not config.load()["enabled"]
    else:
        should_enable = args.state == "on"
    config.set_global_enabled(should_enable)
    print(f"arkitekton {'on' if should_enable else 'off'} ({config.get_global_config_path()})")
    return 0


def run_status(args):
    cfg = config.load()
    model, source = config.resolve_model()
    state = "enabled" if config.is_enabled(cfg) else "disabled"
    if cfg["enabled"] and state == "disabled":
        state += " (ARKITEKTON_DISABLE=1)"
    print(f"state:          {state}")
    print(f"mode:           {cfg['mode']}")
    print(f"session model:  {model} ({source})")
    print(f"global config:  {config.get_global_config_path()}")
    print(f"project config: {config.get_project_config_path()}")
    return 0


def run_session_end(args):
    """Stop hook: count turns from transcript, append a journal entry, print savings summary."""
    try:
        payload = json.load(sys.stdin)
        transcript_path = payload.get("transcript_path", "")
        turns = journal._count_turns(transcript_path) if transcript_path else 0
        model = args.model or os.environ.get("ARKITEKTON_MODEL") or os.environ.get("CLAUDE_MODEL") or "sonnet"
        cfg = config.load()
        pricing = cfg.get("pricing")
        started = time.monotonic()
        summary = journal.session_end(model, turns, transcript_path=transcript_path, pricing=pricing,
                                      session_id=payload.get("session_id"))
        report = cfg.get("savings", {}).get("report", "turn")
        ending = payload.get("hook_event_name") == "SessionEnd"
        # turn: update the state file and print after every turn. session: record quietly each
        # turn (a crash loses nothing), then update the state file and print once, when the
        # SessionEnd hook fires. off: record only.
        if report == "off" or (report == "turn" and ending) or (report == "session" and not ending):
            return 0
        journal.write_session_state(payload.get("session_id"), summary, model, turns,
                                    seconds=time.monotonic() - started)
        # Print a one-line savings summary.
        actual  = summary["cost_actual_usd"]
        saved   = summary["cost_baseline_usd"] - actual
        src     = "" if summary["has_real_tokens"] else " (est)"
        if saved > 0:
            pct = saved / summary["cost_baseline_usd"] * 100
            print(f"ark: session cost ${actual:.4f}{src}  saved ${saved:.4f} ({pct:.0f}%) vs {summary['baseline_tier']}  (proof: /arkitekton report-savings)")
        else:
            print(f"ark: session cost ${actual:.4f}{src}")
    except Exception as error:
        print(f"arkitekton journal: {error}", file=sys.stderr)
    return 0


def run_report(args):
    cfg = config.load()
    pricing = cfg.get("pricing")
    if getattr(args, "savings", False):
        print(journal.savings_report(days=args.days, pricing=pricing))
    else:
        print(journal.report(days=args.days, pricing=pricing))
    return 0


def _find_transcript(session_id):
    """Transcript of one session, or of the newest session in this folder when no id is known."""
    projects = config.get_claude_dir() / "projects"
    if session_id:
        found = sorted(projects.glob(f"*/{session_id}.jsonl"))
        return (found[0] if found else None), session_id
    folder = projects / "".join(c if c.isalnum() else "-" for c in os.getcwd())
    found = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    return (found[0] if found else None), (found[0].stem if found else None)


def run_report_savings(args):
    """Savings of one session, from its transcript: every model and effort change, priced against the baseline."""
    cfg = config.load()
    session_id = args.session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    transcript, session_id = _find_transcript(session_id)
    if transcript is None:
        print(f"No transcript found for session {session_id or '(none)'}. Pass --session ID.")
        return 1
    tier, origin = journal._baseline_choice()
    if args.baseline:
        tier, origin = journal._tier_for_model(args.baseline), "--baseline option"
    own = session_id == os.environ.get("CLAUDE_CODE_SESSION_ID")
    start_model = os.environ.get("ARKITEKTON_MODEL") if own else None
    runs = journal.session_timeline(str(transcript), tier, cfg.get("pricing"), credit_tier=start_model)
    print(journal.format_session_timeline(
        runs, session_id, tier, origin,
        start_model=start_model,
        start_source=os.environ.get("ARKITEKTON_SOURCE") if own else None))
    return 0


def run_reprice(args):
    """Recompute the cost of every recorded session from its transcript. Backs up the database first."""
    db_path = journal._sessions_db_path()
    if db_path.exists():
        backup = db_path.with_name(f"sessions.db.{datetime.now().strftime('%Y%m%d-%H%M%S')}.bak")
        shutil.copy2(db_path, backup)
        print(f"backup: {backup}")
    fixed, missing, collapsed = journal.reprice_sessions(config.load().get("pricing"))
    if collapsed:
        print(f"removed {collapsed} duplicate rows from before 0.6.0 (one row per turn)")
    print(f"repriced {fixed} sessions from their transcripts; {missing} left as recorded (transcript gone)")
    return 0


def run_about(args):
    """What is installed and live: version, where it came from, what runs, what is registered."""
    brain = config.get_claude_dir() / "arkitekton"
    cfg = config.load()
    model, source = config.resolve_model()
    tier, origin = journal._baseline_choice()
    print(f"arkitekton {display_version()}")
    print()
    try:
        fields = dict(line.split(" ", 1) for line in (brain / "SOURCE").read_text().splitlines() if " " in line)
        print(f"installed from:  {fields.get('branch', '?')}@{fields.get('commit', '?')}  ({fields.get('from', '?')})")
        print(f"installed at:    {fields.get('installed', '?')}")
    except OSError:
        print("installed from:  unknown (no SOURCE file: installed before 0.13.0, or running from a dev tree)")
    print(f"code running:    {Path(__file__).resolve().parent}")
    wrapper = doctor._first_claude()
    print(f"claude on PATH:  {wrapper}  ({'arkitekton wrapper' if wrapper and doctor._is_wrapper(wrapper) else 'NOT the wrapper'})")
    print(f"hooks:           {doctor.check_hooks()[0]}  ({doctor.check_hooks()[2]})")
    skill = config.get_claude_dir() / "skills" / "arkitekton" / "SKILL.md"
    print(f"skill:           {skill if skill.exists() else 'not installed'}")
    print(f"state:           {'enabled' if config.is_enabled(cfg) else 'disabled'}, mode {cfg['mode']}")
    print(f"model rule:      {model} ({source})  [applies to the next session]")
    print(f"baseline:        {tier} ({origin})")
    print(f"config:          {config.get_global_config_path()}")
    if os.environ.get("ARKITEKTON_MODEL"):
        print(f"this session:    started on {os.environ['ARKITEKTON_MODEL']} ({os.environ.get('ARKITEKTON_SOURCE', 'unknown')})")
    return 0


def run_costs(args):
    print(journal.format_project_costs(args.project, journal.project_costs(args.project)))
    return 0


def run_savings(args):
    data = journal.query_savings(days=getattr(args, "days", None))
    print(journal.format_savings(data))
    return 0


def run_warn(args):
    """UserPromptSubmit hook. Never blocks a prompt: any failure prints nothing."""
    try:
        cfg = config.load()
        if not config.is_enabled(cfg):
            return 0
        payload = json.load(sys.stdin)
        prompt = payload.get("prompt", "")
        notice = doctor.bypass_notice(payload.get("session_id"))
        if notice:
            print(json.dumps({
                "systemMessage": notice,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": notice},
            }))
            return 0
        current = (
            os.environ.get("CLAUDE_MODEL")
            or os.environ.get("ARKITEKTON_MODEL")
            or config.resolve_model()[0]
        )
        current_tier = classifier.get_tier_of_model(current)
        result = classifier.classify(prompt, cfg)
        if current_tier is None or result["tier"] == current_tier:
            return 0
        note = (
            f"[arkitekton] Complexity suggests {result['recommended_model']} "
            f"(you are on {current}). Switch: /model {result['recommended_model']}"
        )
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": note}}))
    except Exception as error:
        print(f"arkitekton warn: {error}", file=sys.stderr)
    return 0


_RUN_DESCRIPTION = (
    "Decompose a goal into tasks using an orchestrator model, then execute "
    "them in parallel with worker models and a live status display."
)
_RUN_EPILOG = """\
Model aliases:  haiku, sonnet, opus, fable, mythos
Full model IDs: claude-fable-5-2, claude-opus-4-7, claude-haiku-4-5-20251001, etc.
Unknown model values emit a warning at startup and will cause workers to fail
if the model is unavailable.

Thinking effort levels:
  low   routine mechanical work         (haiku default)
  med   moderate analysis               (sonnet default)
  high  deep reasoning required         (opus default)
  ext   maximum effort, use sparingly   (fable/mythos default)

Common aliases are accepted in config (medium -> med, extreme/max -> ext) but
canonical labels are preferred. Unknown labels emit a warning and pass through.

Config files (project overrides global):
  global:  ~/.claude/arkitekton/config.json
  project: .claude/arkitekton.json

Full config reference: docs/customizing.md, section 1
"""


_TIER_ORDER = ("haiku", "sonnet", "opus", "fable", "mythos")


def worker_tier(score, thresholds, promote_above):
    """The model tier a task needs. Stricter than the job classifier: a worker moves off the
    cheap model only when the task is clearly harder, because the planner already chose it."""
    if score >= thresholds["heavy"]:
        return "opus"
    if score >= promote_above:
        return "sonnet"
    return "haiku"


_PROTECTED = re.compile(r"\.claude/(hooks/|settings(\.local)?\.json)")


def split_protected(tasks):
    """Split tasks into (runnable, handed_back).

    A headless worker is refused writes under .claude/hooks/ and .claude/settings*.json, so a
    task that names one of those paths would only fail. It goes back to the user's session,
    together with every task that waits for it, directly or through another task.
    """
    held = {t.id for t in tasks if _PROTECTED.search(t.prompt)}
    changed = True
    while changed:
        changed = False
        for t in tasks:
            if t.id not in held and any(d in held for d in t.depends_on):
                held.add(t.id)
                changed = True
    return [t for t in tasks if t.id not in held], [t for t in tasks if t.id in held]


def assess_workers(tasks, cfg):
    """Raise the model of any task whose text scores harder than the model the planner gave it.

    This is the assessment pass before launch. It only moves a worker up, never down: the
    planner's choice is the floor. Returns (one line per promoted task, score per task id).
    """
    notes, scores = [], {}
    promote_above = cfg.get("job", {}).get("worker_promote_above", 0.60)
    for task in tasks:
        value = classifier.score(task.prompt)
        scores[task.id] = round(value, 3)
        want = worker_tier(value, cfg["thresholds"], promote_above)
        have = classifier.get_tier_of_model(task.model)
        if want in _TIER_ORDER and have in _TIER_ORDER and _TIER_ORDER.index(want) > _TIER_ORDER.index(have):
            notes.append(f"worker {task.id}: {task.model} -> {cfg['models'][want]} "
                         f"[UP, task score {value:.2f}]")
            task.model = cfg["models"][want]
    return notes, scores


def run_job(args):
    cfg = config.load()
    job_cfg = cfg.get("job", {})
    # CLI flags override config when explicitly provided (not None)
    explicit_omodel = getattr(args, "orchestrator_model", None)
    start_model  = job_cfg.get("orchestrator_model", "opus")
    omodel       = explicit_omodel or start_model
    wmodel       = getattr(args, "worker_model", None) or job_cfg.get("worker_model", "haiku")
    max_parallel = getattr(args, "max_parallel", None) or job_cfg.get("max_parallel", 4)
    write_mode   = bool(getattr(args, "write", False) or job_cfg.get("write_mode", False))
    test_command = getattr(args, "test_command", None) or job_cfg.get("test_command", "")
    # A write-mode worker runs the full test suite several times, so it gets its own limits.
    wtimeout     = getattr(args, "timeout", None) or (
        job_cfg.get("write_timeout", 1800) if write_mode else job_cfg.get("worker_timeout", 300))
    wturns       = job_cfg.get("write_max_turns", 60) if write_mode else job_cfg.get("worker_max_turns", 20)
    repo = None
    if write_mode:
        try:
            repo = worktree.check_ready(Path.cwd(), test_command, wtimeout)
        except worktree.WriteModeError as error:
            print(f"arkitekton: {error}", file=sys.stderr)
            return 1
        extra_rules = worktree.project_bash_rules(repo)
        if extra_rules:
            print("[arkitekton] Note: .claude/settings.json in this project also allows workers: "
                  f"{', '.join(extra_rules)}. A broad rule (python, bash) can write outside a worktree. "
                  "git push and web tools stay denied.", file=sys.stderr)
    preamble     = job_cfg.get("orchestrator_preamble", "")
    thinking_map = job_cfg.get("thinking_map", {})
    # CLI --thinking overrides config worker_thinking
    wthinking    = getattr(args, "thinking", None) or job_cfg.get("worker_thinking", "")
    description  = " ".join(args.job)
    real_claude  = orchestrator._find_real_claude()
    # Lean sessions skip user-level plugins, skills and hooks: about 19k tokens of context
    # instead of 170k. Set job.lean_context to false to give workers your full setup.
    extra_args   = runner.lean_args() if job_cfg.get("lean_context", True) else []

    # The planner starts at the configured model. Unless one was given on the command line,
    # the job text is scored first and the planner moves to the model that fits the job.
    adapt_note = ""
    score = None
    if not explicit_omodel and job_cfg.get("orchestrator_adapt", True):
        verdict = classifier.classify(description, cfg)
        score = verdict["score"]
        omodel = verdict["recommended_model"]
        start_tier = classifier.get_tier_of_model(start_model)
        new_tier = classifier.get_tier_of_model(omodel)
        order = ("haiku", "sonnet", "opus", "fable", "mythos")
        if start_tier == new_tier:
            direction = "kept"
        elif start_tier in order and new_tier in order and order.index(new_tier) > order.index(start_tier):
            direction = "UP"
        else:
            direction = "DOWN"
        adapt_note = (f"planner: {start_model} (start) -> {omodel} "
                      f"[{direction}, job score {score:.2f}, tier {verdict['tier']}]")
        print(f"[arkitekton] {adapt_note}", file=sys.stderr)

    import time as _time
    show_orch = cfg.get("tui", {}).get("show_orchestrator", True)
    if not show_orch:
        print(f"[arkitekton] Planning with {omodel}...", file=sys.stderr)
    ostart_time = _time.monotonic()
    allow_questions = not getattr(args, "no_questions", False)
    try:
        try:
            tasks_raw = orchestrator.decompose(
                description, model=omodel, real_claude=real_claude,
                preamble=preamble, default_worker_model=wmodel, extra_args=extra_args,
                allow_questions=allow_questions, write_mode=write_mode,
            )
        except orchestrator.PlannerQuestions as asked:
            answers = _ask_planner_questions(asked.questions)
            if answers is None:
                return 2
            description = f"{description}\n\nAnswers to the planner's questions:\n{answers}"
            tasks_raw = orchestrator.decompose(
                description, model=omodel, real_claude=real_claude,
                preamble=preamble, default_worker_model=wmodel, extra_args=extra_args,
                allow_questions=False, write_mode=write_mode,
            )
    except Exception as error:
        print(f"arkitekton: orchestrator failed: {error}", file=sys.stderr)
        return 1
    oend_time = _time.monotonic()

    tasks = [
        runner.Task(
            id=t["id"],
            title=t.get("title", t["id"]),
            prompt=t["prompt"],
            model=t.get("model", wmodel),
            depends_on=t.get("depends_on", []),
            thinking=t.get("thinking", "") or wthinking,
            timeout=float(wtimeout),
            # A write-mode worker starts in its worktree, so the planner's folder does not apply.
            cwd="" if write_mode else _task_cwd(t.get("cwd")),
            workspace=worktree.Worktree(repo, t["id"], t.get("files", []), test_command, wtimeout)
                      if write_mode else None,
        )
        for t in tasks_raw
    ]
    if not tasks:
        print("arkitekton: orchestrator returned 0 tasks -- nothing to run.", file=sys.stderr)
        return 1

    tasks, handed_back = split_protected(tasks)
    if handed_back:
        print("[arkitekton] Not run (workers cannot write under .claude/hooks or .claude/settings*.json). "
              "Do these in your own session:", file=sys.stderr)
        for t in handed_back:
            print(f"[arkitekton]   {t.id}: {t.title}", file=sys.stderr)
        if not tasks:
            print("arkitekton: every task needs your session -- nothing to run.", file=sys.stderr)
            return 1

    if write_mode:
        problems = worktree.check_plan(tasks)
        if problems:
            print("arkitekton: the plan cannot run in write mode. No worker was started:", file=sys.stderr)
            for problem in problems:
                print(f"  {problem}", file=sys.stderr)
            return 1

    # Folders outside the current one: named by the planner, by --add-dir, or as a task's cwd.
    # Workers get --add-dir for each, so a headless worker is not stopped by a permission prompt.
    work_dirs = []
    task_dirs = [t.cwd for t in tasks if t.cwd]
    for d in list(getattr(tasks_raw, "dirs", [])) + list(getattr(args, "add_dir", None) or []) + task_dirs:
        path = Path(os.path.expanduser(str(d))).resolve()
        if path.is_dir() and str(path) not in work_dirs:
            work_dirs.append(str(path))
    worker_args = list(extra_args)
    if write_mode:
        worker_args = runner.lean_args(guard=True) if extra_args else runner.guard_args()
    for d in work_dirs:
        worker_args += ["--add-dir", d]
    allowed = [str(x) for x in job_cfg.get("worker_allowed_tools") or []]
    if write_mode:
        allowed = worktree.allowed_tools(allowed, test_command, job_cfg.get("lint_commands") or [])
    if allowed:
        # Last: --allowedTools takes a list, and the runner adds its own flags after this.
        worker_args += ["--allowedTools", *allowed]
    if not show_orch:
        print(f"[arkitekton] {len(tasks)} tasks planned.", file=sys.stderr)
    worker_notes, worker_scores = [], {}
    if not getattr(args, "worker_model", None) and job_cfg.get("worker_adapt", True):
        worker_notes, worker_scores = assess_workers(tasks, cfg)
        for note in worker_notes:
            print(f"[arkitekton] {note}", file=sys.stderr)

    output_dir = (
        Path(os.environ.get("CLAUDE_CONFIG_DIR", "") or Path.home() / ".claude")
        / "arkitekton" / "jobs"
        / datetime.now().strftime("%Y%m%d-%H%M%S")
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    # The plan is the only record of which model the planner chose for each task.
    (output_dir / "plan.json").write_text(json.dumps({
        "job": description,
        "orchestrator_model": omodel,
        "orchestrator_start": start_model,
        "orchestrator_score": score,
        "orchestrator_note": adapt_note,
        "worker_notes": worker_notes,
        "worker_scores": worker_scores,
        "work_dirs": work_dirs,
        "write_mode": write_mode,
        "tasks": [{"id": t.id, "title": t.title, "model": t.model, "thinking": t.thinking,
                   "depends_on": t.depends_on, "cwd": t.cwd,
                   "files": t.workspace.files if t.workspace else []} for t in tasks],
        "handed_back": [{"id": t.id, "title": t.title, "prompt": t.prompt} for t in handed_back],
    }, indent=2), encoding="utf-8")

    if getattr(args, "plan_only", False):
        print(f"{'id':<4}{'model':<8}{'waits for':<12}title")
        for t in tasks:
            print(f"{t.id:<4}{t.model:<8}{','.join(t.depends_on) or '-':<12}{t.title}")
        print(f"plan: {output_dir / 'plan.json'}")
        return 0

    for t in tasks:
        if t.workspace:
            # Added after the model assessment, so these fixed rules do not raise a task's score.
            t.prompt += worktree.worker_rules(t.workspace, test_command)

    _complete, errors, _skipped = runner.run(
        tasks,
        real_claude=real_claude,
        max_parallel=max_parallel,
        worker_timeout=wtimeout,
        worker_max_turns=wturns,
        job_title=description,
        omodel=omodel,
        output_dir=output_dir,
        thinking_map=thinking_map,
        color_cfg=cfg.get("tui", {}),
        ostart_time=ostart_time,
        oend_time=oend_time,
        extra_args=worker_args,
    )
    if write_mode:
        _report_write_mode(tasks, output_dir)
    return 0 if errors == 0 else 1


def _report_write_mode(tasks, output_dir):
    """Say for each task whether its branch was merged, and where unmerged work and questions are."""
    print("[arkitekton] Write mode:")
    for t in tasks:
        ws = t.workspace
        ws.collect_questions()
        if t.status == runner.Status.SKIPPED:
            outcome = "not run"
        else:
            outcome = ws.note or "NOT merged: " + (t.error.strip().splitlines() or ["the worker failed"])[0]
        print(f"  {t.id}: {outcome}  ({t.title})")
        if ws.path.exists():
            print(f"     kept for you: branch {ws.branch}, folder {ws.path}")
        if ws.questions:
            questions = Path(output_dir) / f"{t.id}-{worktree.QUESTIONS_FILE}"
            questions.write_text(ws.questions, encoding="utf-8")
            print(f"     open questions: {questions}")


def _task_cwd(raw):
    """The planner's folder for a task, resolved. "" when unset or not an existing folder."""
    if not raw:
        return ""
    path = Path(os.path.expanduser(str(raw))).resolve()
    return str(path) if path.is_dir() else ""


def _ask_planner_questions(questions):
    """Ask the planner's questions once, before any worker starts.

    At a terminal each question is asked in turn (Enter takes the recommendation). Without a
    terminal (for example when Claude runs the job), the questions are printed and None is
    returned, so the caller can answer them and run the job again.
    """
    print("[arkitekton] The planner needs answers before it splits the job:")
    for i, q in enumerate(questions, 1):
        print(f"  {i}. {q.get('question')}")
        if q.get("recommendation"):
            print(f"     recommended: {q['recommendation']}")
    if not sys.stdin.isatty():
        print("Run the job again with the answers added to the goal text, "
              "or add --no-questions to let the planner choose.")
        return None
    lines = []
    for i, q in enumerate(questions, 1):
        reply = input(f"Answer {i} (Enter = recommended): ").strip()
        lines.append(f"- {q.get('question')} -> {reply or q.get('recommendation') or 'no preference'}")
    return "\n".join(lines)


def _flatten(prefix, node, out):
    for key, value in node.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict) and key not in ("models", "pricing", "thinking_map"):
            _flatten(name + ".", value, out)
        else:
            out[name] = value


def run_config(args):
    """Show, read, change or clear one setting in the global config."""
    action = args.action
    if action == "show":
        merged, flat, mine = config.load(), {}, {}
        _flatten("", merged, flat)
        _flatten("", config.read_json(config.get_global_config_path()), mine)
        for key in sorted(flat):
            mark = "*" if key in mine else " "
            print(f"{mark} {key} = {json.dumps(flat[key])}")
        print("\n* = set in your global config. Others are built-in defaults.")
        print(f"Change one: arkitekton config set KEY VALUE   ({config.get_global_config_path()})")
        return 0
    if not args.key:
        print(f"arkitekton config {action}: KEY needed", file=sys.stderr)
        return 1
    try:
        if action == "get":
            flat = {}
            _flatten("", config.load(), flat)
            if args.key not in flat:
                print(f"unknown key '{args.key}'", file=sys.stderr)
                return 1
            print(json.dumps(flat[args.key]))
        elif action == "set":
            if args.value is None:
                print("arkitekton config set: VALUE needed", file=sys.stderr)
                return 1
            value = config.set_global_value(args.key, args.value)
            print(f"{args.key} = {json.dumps(value)}   (applies from the next session)")
        else:
            was_set = config.unset_global_value(args.key)
            print(f"{args.key}: {'cleared, default applies' if was_set else 'was not set'}   (applies from the next session)")
    except config.ConfigError as error:
        print(f"arkitekton: {error}", file=sys.stderr)
        return 1
    return 0


def run_configure(args):
    from arkitekton import tui
    return tui.run()


def run_restore_config(args):
    if args.list_backups:
        backups = config.list_config_backups()
        if not backups:
            print("No config backups found.")
        else:
            for b in reversed(backups):  # newest first
                print(b)
        return 0

    if args.factory:
        source = config.restore_config(backup_path=None)
        print(f"Config restored from factory defaults: {source}")
        return 0

    backups = config.list_config_backups()
    if args.backup:
        source = config.restore_config(backup_path=args.backup)
    elif backups:
        source = config.restore_config(backup_path=backups[-1])
    else:
        print("No backups available. Use --factory to restore factory defaults.", file=sys.stderr)
        return 1
    print(f"Config restored from: {source}")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="advisor")
    parser.add_argument("--version", action="version", version=f"arkitekton {display_version()}")
    commands = parser.add_subparsers(dest="command", required=True)

    classify = commands.add_parser("classify", help="score a prompt (reads stdin when TEXT is omitted)")
    classify.add_argument("text", nargs="?")
    classify.set_defaults(run=run_classify)

    cfgp = commands.add_parser("config", help="show, get, set or unset one setting in the global config")
    cfgp.add_argument("action", choices=["show", "get", "set", "unset"])
    cfgp.add_argument("key", nargs="?")
    cfgp.add_argument("value", nargs="?")
    cfgp.set_defaults(run=run_config)
    session_start = commands.add_parser("session-start", help="print the model the wrapper should launch with")
    session_start.set_defaults(run=run_session_start)

    toggle = commands.add_parser("toggle", help="turn arkitekton on or off globally")
    toggle.add_argument("state", nargs="?", choices=("on", "off"))
    toggle.set_defaults(run=run_toggle)

    status = commands.add_parser("status", help="show current config and session model")
    status.set_defaults(run=run_status)

    doc = commands.add_parser("doctor", help="check that the wrapper, hooks, config and journal work")
    doc.add_argument("--quiet", action="store_true", help="print only problems, to stderr (used by the wrapper)")
    doc.add_argument("--fix", action="store_true", help="remove duplicate wrapper PATH lines from shell profiles (backup first)")
    doc.set_defaults(run=doctor.run_doctor)

    warn = commands.add_parser("warn", help="UserPromptSubmit hook entry point (JSON on stdin)")
    warn.set_defaults(run=run_warn)

    session_end = commands.add_parser("session-end", help="Stop hook: append session stats to cost journal (JSON on stdin)")
    session_end.add_argument("--model", default=None, help="override model (default: $ARKITEKTON_MODEL or $CLAUDE_MODEL)")
    session_end.set_defaults(run=run_session_end)

    rep = commands.add_parser("report", help="print spend report from the cost journal")
    rep.add_argument("--days", type=int, default=None, metavar="N", help="limit to last N days (default: all time)")
    rep.add_argument("--savings", action="store_true", help="show savings vs baseline model instead of model mix report")
    rep.set_defaults(run=run_report)

    costs = commands.add_parser("costs", help="USD spent and saved by the sessions of one project folder (used by the system tests)")
    costs.add_argument("project", help="project folder name as recorded in the journal")
    costs.set_defaults(run=run_costs)

    sav = commands.add_parser("savings", help="show actual vs baseline cost savings from the sessions table")
    sav.add_argument("--days", type=int, default=None, metavar="N", help="limit to last N days (default: all time)")
    sav.set_defaults(run=run_savings)

    rs = commands.add_parser("report-savings", help="savings of one session: every model and effort change, priced against the baseline")
    rs.add_argument("--session", default=None, metavar="ID", help="session id (default: this session, else the newest in this folder)")
    rs.add_argument("--baseline", default=None, metavar="MODEL", help="price against this model instead of the configured baseline")
    rs.set_defaults(run=run_report_savings)

    pf = commands.add_parser("proof", help="proof of performance: the same tasks on the baseline and a cheaper model, real charges and answer checks")
    pf.add_argument("--yes", action="store_true", help="run it (without this, only the plan and the cost estimate are shown)")
    pf.add_argument("--baseline", default=None, metavar="MODEL", help="the static model (default: your configured baseline)")
    pf.add_argument("--cheap", default="haiku", metavar="MODEL", help="the cheaper model to test (default: haiku)")
    pf.add_argument("--tasks-file", default=None, metavar="FILE", help='JSON list of {"prompt": "...", "expect": "regex"} to test your own work')
    pf.add_argument("--limit", type=int, default=None, metavar="N", help="use only the first N tasks")
    pf.add_argument("--lean", action="store_true", help="start without user-level plugins and hooks (much cheaper, less like your daily setup)")
    pf.add_argument("--no-save", action="store_true", help="do not write the result to ~/.claude/arkitekton/proof/")
    pf.set_defaults(run=proof.run_proof)

    ab = commands.add_parser("about", help="what is installed and live: version, source, wrapper, hooks, skill, model rule, baseline")
    ab.set_defaults(run=run_about)

    rp = commands.add_parser("reprice", help="recompute recorded session costs from their transcripts (fixes rows written before 0.11.0)")
    rp.set_defaults(run=run_reprice)

    job = commands.add_parser(
        "run",
        help="run a multi-agent job (orchestrator decomposes, workers execute)",
        description=_RUN_DESCRIPTION,
        epilog=_RUN_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    job.add_argument("job", nargs="+", help="job description (quote or space-separate words)")
    job.add_argument(
        "--orchestrator-model", metavar="MODEL", default=None,
        help="model for the planner. Given, it is used as is. Omitted, the planner starts at config "
             "job.orchestrator_model and moves up or down to fit the job (job.orchestrator_adapt). "
             "Accepts alias (haiku/sonnet/opus/fable/mythos) or full model ID.",
    )
    job.add_argument(
        "--plan-only", action="store_true",
        help="plan the job, print the task table and write plan.json, but run no workers",
    )
    job.add_argument(
        "--worker-model", metavar="MODEL", default=None,
        help="default model for workers when orchestrator does not assign one "
             "(overrides config job.worker_model; default: haiku)",
    )
    job.add_argument(
        "--max-parallel", metavar="N", type=int, default=None,
        help="maximum concurrent worker sessions (overrides config job.max_parallel; default: 4)",
    )
    job.add_argument(
        "--timeout", metavar="SEC", type=int, default=None,
        help="seconds before a worker session is killed (overrides config job.worker_timeout; default: 300)",
    )
    job.add_argument(
        "--thinking", metavar="LEVEL", default=None,
        choices=["low", "med", "high", "ext"],
        help="override thinking effort for all workers: low, med, high, ext "
             "(default: derived from each task's model tier via thinking_map config)",
    )
    job.add_argument(
        "--no-questions", action="store_true",
        help="the planner may not ask questions first; it picks the most reasonable reading",
    )
    job.add_argument(
        "--add-dir", metavar="DIR", action="append", default=None,
        help="folder outside the current one that workers may use (repeatable); "
             "the planner can also name folders itself",
    )
    job.add_argument(
        "--write", action="store_true",
        help="workers change files: each task gets its own git worktree on branch ark/<task-id>, "
             "and its commits are merged only when the test command passes (config job.write_mode)",
    )
    job.add_argument(
        "--test-command", metavar="CMD", default=None,
        help="command that runs the full test suite, for --write (overrides config job.test_command)",
    )
    job.set_defaults(run=run_job)

    configure = commands.add_parser(
        "configure",
        help="interactive config editor (curses TUI)",
    )
    configure.set_defaults(run=run_configure)

    restore = commands.add_parser(
        "restore-config",
        help="restore global config from a backup or factory defaults",
    )
    restore.add_argument(
        "--factory", action="store_true",
        help="restore from factory defaults (config/.defaults/global.json)",
    )
    restore.add_argument(
        "--list", action="store_true", dest="list_backups",
        help="list available config backups",
    )
    restore.add_argument(
        "backup", nargs="?", metavar="BACKUP",
        help="path to a backup file (from --list); omit to restore most recent",
    )
    restore.set_defaults(run=run_restore_config)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except config.ConfigError as error:
        print(f"arkitekton: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
