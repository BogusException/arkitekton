"""architekton CLI: classify, session-start, toggle, status, warn, session-end, report, run."""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from architekton import classifier, config, doctor, fingerprint, journal, orchestrator, runner


def run_classify(args):
    text = args.text if args.text is not None else sys.stdin.read()
    print(json.dumps(classifier.classify(text, config.load())))
    return 0


def run_session_start(args):
    """Print "model<TAB>source" for the wrapper, or nothing to leave claude alone."""
    cfg = config.load()
    if not config.is_enabled(cfg) or cfg["mode"] == "advisory":
        return 0
    model, source = config.resolve_model()
    if source == "default":
        fp = fingerprint.detect()
        if fp["tier"] is not None:
            model = cfg["models"][fp["tier"]]
            source = f"project-fingerprint ({fp['reason']})"
    print(f"{model}\t{source}")
    return 0


def run_toggle(args):
    if args.state is None:
        should_enable = not config.load()["enabled"]
    else:
        should_enable = args.state == "on"
    config.set_global_enabled(should_enable)
    print(f"architekton {'on' if should_enable else 'off'} ({config.get_global_config_path()})")
    return 0


def run_status(args):
    cfg = config.load()
    model, source = config.resolve_model()
    state = "enabled" if config.is_enabled(cfg) else "disabled"
    if cfg["enabled"] and state == "disabled":
        state += " (ARCHITEKTON_DISABLE=1)"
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
        model = args.model or os.environ.get("ARCHITEKTON_MODEL") or os.environ.get("CLAUDE_MODEL") or "sonnet"
        cfg = config.load()
        pricing = cfg.get("pricing")
        started = time.monotonic()
        summary = journal.session_end(model, turns, transcript_path=transcript_path, pricing=pricing,
                                      session_id=payload.get("session_id"))
        if cfg.get("savings", {}).get("report", "turn") == "turn":
            journal.write_session_state(payload.get("session_id"), summary, model, turns,
                                        seconds=time.monotonic() - started)
        # Print a one-line savings summary so users see it at session end.
        actual  = summary["cost_actual_usd"]
        saved   = summary["cost_baseline_usd"] - actual
        src     = "" if summary["has_real_tokens"] else " (est)"
        if saved > 0:
            pct = saved / summary["cost_baseline_usd"] * 100
            print(f"ark: session cost ${actual:.4f}{src}  saved ${saved:.4f} ({pct:.0f}%) vs {summary['baseline_tier']}")
        else:
            print(f"ark: session cost ${actual:.4f}{src}")
    except Exception as error:
        print(f"architekton journal: {error}", file=sys.stderr)
    return 0


def run_report(args):
    cfg = config.load()
    pricing = cfg.get("pricing")
    if getattr(args, "savings", False):
        print(journal.savings_report(days=args.days, pricing=pricing))
    else:
        print(journal.report(days=args.days, pricing=pricing))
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
            or os.environ.get("ARCHITEKTON_MODEL")
            or config.resolve_model()[0]
        )
        current_tier = classifier.get_tier_of_model(current)
        result = classifier.classify(prompt, cfg)
        if current_tier is None or result["tier"] == current_tier:
            return 0
        note = (
            f"[architekton] Complexity suggests {result['recommended_model']} "
            f"(you are on {current}). Switch: /model {result['recommended_model']}"
        )
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": note}}))
    except Exception as error:
        print(f"architekton warn: {error}", file=sys.stderr)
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
  global:  ~/.claude/architekton/config.json
  project: .claude/architekton.json

Full config reference: docs/customizing.md, section 1
"""


def run_job(args):
    cfg = config.load()
    job_cfg = cfg.get("job", {})
    # CLI flags override config when explicitly provided (not None)
    explicit_omodel = getattr(args, "orchestrator_model", None)
    start_model  = job_cfg.get("orchestrator_model", "opus")
    omodel       = explicit_omodel or start_model
    wmodel       = getattr(args, "worker_model", None) or job_cfg.get("worker_model", "haiku")
    max_parallel = getattr(args, "max_parallel", None) or job_cfg.get("max_parallel", 4)
    wtimeout     = getattr(args, "timeout", None) or job_cfg.get("worker_timeout", 300)
    wturns       = job_cfg.get("worker_max_turns", 20)
    preamble     = job_cfg.get("orchestrator_preamble", "")
    thinking_map = job_cfg.get("thinking_map", {})
    # CLI --thinking overrides config worker_thinking
    wthinking    = getattr(args, "thinking", None) or job_cfg.get("worker_thinking", "")
    description  = " ".join(args.job)
    real_claude  = orchestrator._find_real_claude()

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
        print(f"[architekton] {adapt_note}", file=sys.stderr)

    import time as _time
    show_orch = cfg.get("tui", {}).get("show_orchestrator", True)
    if not show_orch:
        print(f"[architekton] Planning with {omodel}...", file=sys.stderr)
    ostart_time = _time.monotonic()
    try:
        tasks_raw = orchestrator.decompose(
            description, model=omodel, real_claude=real_claude,
            preamble=preamble, default_worker_model=wmodel,
        )
    except Exception as error:
        print(f"architekton: orchestrator failed: {error}", file=sys.stderr)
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
        )
        for t in tasks_raw
    ]
    if not tasks:
        print("architekton: orchestrator returned 0 tasks -- nothing to run.", file=sys.stderr)
        return 1
    if not show_orch:
        print(f"[architekton] {len(tasks)} tasks planned.", file=sys.stderr)

    output_dir = (
        Path(os.environ.get("CLAUDE_CONFIG_DIR", "") or Path.home() / ".claude")
        / "architekton" / "jobs"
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
        "tasks": [{"id": t.id, "title": t.title, "model": t.model, "thinking": t.thinking,
                   "depends_on": t.depends_on} for t in tasks],
    }, indent=2), encoding="utf-8")

    if getattr(args, "plan_only", False):
        print(f"{'id':<4}{'model':<8}{'waits for':<12}title")
        for t in tasks:
            print(f"{t.id:<4}{t.model:<8}{','.join(t.depends_on) or '-':<12}{t.title}")
        print(f"plan: {output_dir / 'plan.json'}")
        return 0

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
    )
    return 0 if errors == 0 else 1


def run_configure(args):
    from architekton import tui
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
    commands = parser.add_subparsers(dest="command", required=True)

    classify = commands.add_parser("classify", help="score a prompt (reads stdin when TEXT is omitted)")
    classify.add_argument("text", nargs="?")
    classify.set_defaults(run=run_classify)

    session_start = commands.add_parser("session-start", help="print the model the wrapper should launch with")
    session_start.set_defaults(run=run_session_start)

    toggle = commands.add_parser("toggle", help="turn architekton on or off globally")
    toggle.add_argument("state", nargs="?", choices=("on", "off"))
    toggle.set_defaults(run=run_toggle)

    status = commands.add_parser("status", help="show current config and session model")
    status.set_defaults(run=run_status)

    doc = commands.add_parser("doctor", help="check that the wrapper, hooks, config and journal work")
    doc.add_argument("--quiet", action="store_true", help="print only problems, to stderr (used by the wrapper)")
    doc.set_defaults(run=doctor.run_doctor)

    warn = commands.add_parser("warn", help="UserPromptSubmit hook entry point (JSON on stdin)")
    warn.set_defaults(run=run_warn)

    session_end = commands.add_parser("session-end", help="Stop hook: append session stats to cost journal (JSON on stdin)")
    session_end.add_argument("--model", default=None, help="override model (default: $ARCHITEKTON_MODEL or $CLAUDE_MODEL)")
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
        print(f"architekton: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
