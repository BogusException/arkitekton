#!/usr/bin/env bash
# System test: does arkitekton plan a job dynamically and run it on mixed models?
#
#   bash scripts/system-test.sh dynamic-job      (or run this file directly; --keep keeps the work folder)
#
# Runs one real job on a copy of the sample project, from a terminal so you see the live
# status table (planner row, one row per worker, model, time, state). The job text names
# no models and no task count. It only describes work of different difficulty, so the
# split is the planner's decision. The test then checks the decision:
#   - the planner made at least 3 tasks
#   - at least 2 different models were chosen
#   - at least 2 tasks could start at once (no dependencies)
#   - every task wrote a result and the run exited 0
#   - the cost journal recorded at least 2 different models for it
# Options from scripts/system-test.sh: ST_MASTER pins the planner, ST_WORKERS limits parallel workers,
# ST_WORKER_MODEL sets the default worker model.
# Uses live Claude calls: about 90 seconds and roughly $1 to $2.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
JOBS_DIR="$CLAUDE_DIR/architekton/jobs"
JOURNAL="$CLAUDE_DIR/architekton/cost-journal.jsonl"
KEEP=0
[[ "${1:-}" == "--keep" ]] && KEEP=1

JOB='Work on the small Python project in the current folder.
Part 1: for every .py file, write a file named after it with the suffix .funcs.txt that lists each function with a one-line description.
Part 2: find the most serious bugs or unhandled edge cases in validator.py and in transformer.py, at most three each, one or two sentences per bug with a suggested fix.
Part 3: using everything found in parts 1 and 2, write PLAN.md, a prioritized improvement plan of at most ten lines.
Keep every answer short.'

WORK="$(mktemp -d)"
cleanup() { [[ "$KEEP" == "1" ]] && echo "kept: $WORK" || rm -rf "$WORK"; }
trap cleanup EXIT
cp "$REPO"/tests/benchmarks/sample_jobs/small_project/*.py "$WORK/"
journal_before=0
[[ -f "$JOURNAL" ]] && journal_before="$(wc -l <"$JOURNAL")"
marker="$WORK/.start"
touch "$marker"

echo
echo "== running the job (limit 170 s) =="
status=0
(cd "$WORK" && timeout 170 python3 "$REPO/src/architekton/advisor.py" run \
  --orchestrator-model "${ST_MASTER:-sonnet}" --timeout 110 --max-parallel "${ST_WORKERS:-6}" ${ST_WORKER_MODEL:+--worker-model "$ST_WORKER_MODEL"} "$JOB") || status=$?

plan="$(find "$JOBS_DIR" -name plan.json -newer "$marker" 2>/dev/null | sort | tail -1)"
[[ -n "$plan" ]] || { echo "FAIL: the run left no plan.json under $JOBS_DIR (planner failed or timed out, exit $status)." >&2; exit 1; }

echo
echo "== what it cost (USD) =="
PYTHONPATH="$REPO/src" python3 -m architekton.advisor costs "$(basename "$WORK")"

echo
echo "== checking the planner's decisions =="
PLAN="$plan" RUN_STATUS="$status" JOURNAL="$JOURNAL" JOURNAL_BEFORE="$journal_before" python3 -I - <<'PY'
import json, os, sys
from pathlib import Path

plan = json.loads(Path(os.environ["PLAN"]).read_text())
jobdir = Path(os.environ["PLAN"]).parent
tasks = plan["tasks"]
models = sorted({t["model"] for t in tasks})
parallel = [t for t in tasks if not t["depends_on"]]
missing = [t["id"] for t in tasks if not (jobdir / f"{t['id']}.txt").is_file() or not (jobdir / f"{t['id']}.txt").stat().st_size]

journal_models = set()
try:
    lines = Path(os.environ["JOURNAL"]).read_text().splitlines()[int(os.environ["JOURNAL_BEFORE"]):]
    journal_models = {json.loads(line).get("model") for line in lines if line.strip()}
except (OSError, ValueError):
    pass

print(f"  planner model : {plan['orchestrator_model']}")
print(f"  {'id':<4}{'model':<8}{'thinking':<9}{'waits for':<12}title")
for t in tasks:
    print(f"  {t['id']:<4}{t['model']:<8}{(t['thinking'] or '-'):<9}{','.join(t['depends_on']) or '-':<12}{t['title']}")
print()

checks = [
    (f"planner made {len(tasks)} tasks (need 3 or more)", len(tasks) >= 3),
    (f"planner chose {len(models)} models: {', '.join(models)} (need 2 or more)", len(models) >= 2),
    (f"{len(parallel)} tasks can start at once (need 2 or more)", len(parallel) >= 2),
    ("every task wrote a result" + (f" (missing: {', '.join(missing)})" if missing else ""), not missing),
    (f"run exited {os.environ['RUN_STATUS']}", os.environ["RUN_STATUS"] == "0"),
    (f"journal recorded models: {', '.join(sorted(m for m in journal_models if m))} (need 2 or more)", len({m for m in journal_models if m}) >= 2),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
print(f"\n  details: {jobdir}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
