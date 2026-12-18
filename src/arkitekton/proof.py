"""Proof of performance: the same tasks on the baseline model and on a cheaper one, with real charges.

`arkitekton proof` runs each task twice through the real claude binary. Claude Code reports the
true cost of each run (total_cost_usd), and each answer is checked against an expected pattern,
so a saving only counts when the cheaper model got the task right.
"""

import json
import os
import re
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from arkitekton import config, journal, orchestrator, runner

# Small, mechanical tasks with one checkable answer. A check looks for the answer anywhere in the
# reply, so a project rule that adds a header or a closing line does not fail a correct answer. They stand for the work a cheaper model
# should handle. The last one is harder on purpose: a failure there is a real result.
DEFAULT_TASKS = [
    {"id": "T1", "prompt": "What does this Python print? print(sum(i*i for i in range(1, 6))) Reply with only the number.",
     "expect": r"(?<![\w.])55(?![\w.%])"},
    {"id": "T2", "prompt": "Convert to JSON. Reply with only the JSON: name=Ada, age=36",
     "expect": r'\{\s*"name"\s*:\s*"Ada"\s*,\s*"age"\s*:\s*36\s*\}'},
    {"id": "T3", "prompt": "List the email addresses in this text, one per line, nothing else: Contact bob@x.org or ann@y.com for help.",
     "expect": r"(?s)bob@x\.org.*ann@y\.com"},
    {"id": "T4", "prompt": "Sort these words alphabetically, one per line, nothing else: pear, apple, fig, banana",
     "expect": r"(?s)apple.*banana.*fig.*pear"},
    {"id": "T5", "prompt": "In def last(xs): return xs[len(xs)] what exception does last([1, 2]) raise? Reply with only the exception name.",
     "expect": r"\bIndexError\b"},
    {"id": "T6", "prompt": "How many prime numbers are there between 100 and 150? Reply with only the number.",
     "expect": r"(?<![\w.])10(?![\w.%])"},
]


def passes(answer, expect):
    """True when the answer matches the expected pattern. No pattern means no quality check."""
    if not expect:
        return None
    return re.search(expect, answer or "") is not None


def load_tasks(path=None, limit=None):
    tasks = DEFAULT_TASKS
    if path:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        tasks = [{"id": t.get("id") or f"U{i + 1}", "prompt": t["prompt"], "expect": t.get("expect")}
                 for i, t in enumerate(raw)]
    return tasks[:limit] if limit else tasks


def run_one(real_claude, model, prompt, cwd, extra_args=()):
    """One real claude call. Returns the session id, the charge Claude Code reports, the answer, seconds."""
    session_id = str(uuid.uuid4())
    started = time.monotonic()
    proc = subprocess.run(
        [real_claude, "--print", "--output-format", "json", "--model", model, "--session-id", session_id,
         *extra_args, "-p", prompt],
        capture_output=True, text=True, cwd=cwd, stdin=subprocess.DEVNULL, timeout=300,
        env={**os.environ, "ARKITEKTON_DISABLE": "1", "ARKITEKTON_MODEL": model, "ARKITEKTON_SOURCE": "proof"})
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"session_id": session_id, "cost": 0.0, "answer": "", "seconds": time.monotonic() - started,
                "error": (proc.stderr or proc.stdout or "no output").strip()[:200]}
    return {"session_id": session_id, "cost": float(data.get("total_cost_usd") or 0.0),
            "answer": data.get("result") or "", "seconds": time.monotonic() - started, "error": None}


def run_all(tasks, baseline, cheap, real_claude, cwd, extra_args=(), runner_fn=run_one):
    """Run every task on both models. The two models run side by side, each one task after another."""
    def lane(model):
        return [runner_fn(real_claude, model, t["prompt"], cwd, extra_args) for t in tasks]
    with ThreadPoolExecutor(max_workers=2) as pool:
        base_future, cheap_future = pool.submit(lane, baseline), pool.submit(lane, cheap)
        return base_future.result(), cheap_future.result()


def projection_usd(session_id, baseline_tier, pricing):
    """What arkitekton's own journal math says this session would cost on the baseline model."""
    found = sorted((config.get_claude_dir() / "projects").glob(f"*/{session_id}.jsonl"))
    if not found:
        return None
    return sum(r["baseline_usd"] for r in journal.session_timeline(str(found[0]), baseline_tier, pricing))


def estimate_usd(baseline, cheap, count, pricing=None):
    """Upper estimate of the cost of a proof run, from the context size of the latest session."""
    pricing = pricing or journal._DEFAULT_PRICING
    context = 50_000
    try:
        con = journal._ensure_sessions_db(journal._sessions_db_path())
        row = con.execute("SELECT tokens_context FROM sessions WHERE tokens_context > 0 ORDER BY id DESC LIMIT 1").fetchone()
        con.close()
        context = row[0] if row else context
    except Exception:
        pass
    total = 0.0
    for model in (baseline, cheap):
        rate = pricing.get(journal._tier_for_model(model), journal._DEFAULT_PRICING["sonnet"])["input_per_1m"] / 1_000_000
        total += count * context * rate * 2.0  # a first call writes the context to the cache at 2x
    return total, context


def summarize(tasks, base_runs, cheap_runs):
    rows = []
    for task, b, c in zip(tasks, base_runs, cheap_runs):
        rows.append({"id": task["id"], "base_cost": b["cost"], "cheap_cost": c["cost"],
                     "base_ok": passes(b["answer"], task.get("expect")), "cheap_ok": passes(c["answer"], task.get("expect")),
                     "base_seconds": b["seconds"], "cheap_seconds": c["seconds"],
                     "base_answer": b["answer"][:500], "cheap_answer": c["answer"][:500],
                     "error": b.get("error") or c.get("error")})
    checked = [r for r in rows if r["cheap_ok"] is not None]
    base_cost, cheap_cost = sum(r["base_cost"] for r in rows), sum(r["cheap_cost"] for r in rows)
    return {
        "rows": rows, "base_cost": base_cost, "cheap_cost": cheap_cost, "saved": base_cost - cheap_cost,
        "saved_pct": (base_cost - cheap_cost) / base_cost * 100 if base_cost > 0 else 0.0,
        "checked": len(checked), "cheap_passed": sum(1 for r in checked if r["cheap_ok"]),
        "base_passed": sum(1 for r in checked if r["base_ok"]),
        "failed_tasks": [r["id"] for r in checked if not r["cheap_ok"]],
    }


def _mark(ok):
    return "-" if ok is None else ("pass" if ok else "FAIL")


def format_report(summary, baseline, cheap, projected=None):
    lines = [f"Proof of performance: {cheap} against the {baseline} baseline", "",
             "Costs are what Claude Code charged for each real run (total_cost_usd).", "",
             f"{'task':<6}{baseline + ' cost':>14}{cheap + ' cost':>14}{baseline:>10}{cheap:>10}"]
    lines.append("-" * len(lines[-1]))
    for r in summary["rows"]:
        lines.append(f"{r['id']:<6}{'$%.4f' % r['base_cost']:>14}{'$%.4f' % r['cheap_cost']:>14}"
                     f"{_mark(r['base_ok']):>10}{_mark(r['cheap_ok']):>10}")
    lines.append("-" * len(lines[-1]))
    lines.append(f"{'TOTAL':<6}{'$%.4f' % summary['base_cost']:>14}{'$%.4f' % summary['cheap_cost']:>14}"
                 f"{str(summary['base_passed']) + '/' + str(summary['checked']):>10}"
                 f"{str(summary['cheap_passed']) + '/' + str(summary['checked']):>10}")
    lines.append("")
    lines.append(f"Saved ${summary['saved']:.4f} ({summary['saved_pct']:.0f}%) by running these tasks on {cheap}.")
    if summary["checked"]:
        if summary["cheap_passed"]:
            lines.append(f"Cost per correct answer: {baseline} ${summary['base_cost'] / max(summary['base_passed'], 1):.4f}, "
                         f"{cheap} ${summary['cheap_cost'] / summary['cheap_passed']:.4f}.")
        if summary["failed_tasks"]:
            lines.append(f"{cheap} FAILED {', '.join(summary['failed_tasks'])}. The saving holds only for the tasks it passes. "
                         f"Keep tasks like those on {baseline}.")
        else:
            lines.append(f"{cheap} passed every check, so the saving costs no quality on these tasks.")
    else:
        lines.append("These tasks have no expected answer, so quality was not checked. Compare the answers yourself.")
    if projected:
        error = (projected - summary["base_cost"]) / summary["base_cost"] * 100 if summary["base_cost"] else 0.0
        lines.append(f"arkitekton's own projection of the {baseline} cost from the {cheap} runs: ${projected:.4f}. "
                     f"The real {baseline} runs cost ${summary['base_cost']:.4f} ({error:+.0f}%).")
    errors = [r for r in summary["rows"] if r["error"]]
    if errors:
        lines.append(f"{len(errors)} run(s) returned no result ({errors[0]['id']}: {errors[0]['error']}). Their cost shows as $0.")
    lines.append("Scope: small tasks with one right answer. Your own work may differ: pass --tasks-file to test it.")
    return "\n".join(lines)


def run_proof(args):
    cfg = config.load()
    baseline = args.baseline or journal._baseline_choice()[0]
    cheap = args.cheap
    tasks = load_tasks(args.tasks_file, args.limit)
    extra = runner.lean_args() if args.lean else []
    estimate, context = estimate_usd(baseline, cheap, len(tasks), cfg.get("pricing"))
    if not args.yes:
        print(f"Proof plan: {len(tasks)} tasks, each run on {baseline} and on {cheap} ({2 * len(tasks)} real Claude calls).")
        print(f"Estimated cost: up to ${estimate:.2f}. Your sessions load about {context:,} tokens of fixed context "
              "(--lean uses far less).")
        print("Run it with: /arkitekton proof --yes")
        return 0
    real_claude = orchestrator._find_real_claude()
    base_runs, cheap_runs = run_all(tasks, baseline, cheap, real_claude, os.getcwd(), extra)
    summary = summarize(tasks, base_runs, cheap_runs)
    projected = None
    pieces = [projection_usd(r["session_id"], journal._tier_for_model(baseline), cfg.get("pricing")) for r in cheap_runs]
    if all(p is not None for p in pieces):
        projected = sum(pieces)
    print(format_report(summary, baseline, cheap, projected))
    if not args.no_save:
        out = config.get_claude_dir() / "arkitekton" / "proof"
        out.mkdir(parents=True, exist_ok=True)
        target = out / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        target.write_text(json.dumps({"baseline": baseline, "cheap": cheap, "summary": summary,
                                      "projected_baseline_usd": projected}, indent=2), encoding="utf-8")
        print(f"Saved: {target}")
    return 0
