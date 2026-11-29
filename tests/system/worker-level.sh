#!/usr/bin/env bash
# System test: workers are matched to their tasks before launch. Nothing is forced.
#
#   bash scripts/system-test.sh worker-level
#
# One job mixes trivial work with hard work. The planner splits it and gives each task a model.
# Before launch, arkitekton scores every task and raises any worker whose task is harder than
# the model it was given. The test plans the job (no workers run) and reads plan.json:
#   - every task has a score
#   - no worker sits below the model its own task text calls for
#   - any promotion that happened is listed with its score
# The job text names no model and no task count.
# Live Claude calls: about 30 to 60 seconds, a few cents.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
JOBS_DIR="$CLAUDE_DIR/architekton/jobs"
JOB='Fix the typo in the README title. Rename the variable foo to bar in utils.py. Design a distributed lock manager with fencing tokens, and prove its safety under network partitions and clock skew. Keep the plan short.'

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
touch "$WORK/.start"

(cd "$WORK" && timeout 110 python3 "$REPO/src/architekton/advisor.py" run --plan-only "$JOB") || echo "exit $?"

echo
echo "== what it cost (USD): the planner =="
PYTHONPATH="$REPO/src" python3 -m architekton.advisor costs "$(basename "$WORK")"

echo
echo "== workers and promotions =="
WORK="$WORK" JOB="$JOB" JOBS_DIR="$JOBS_DIR" REPO="$REPO" python3 -I - <<'PY'
import json, os, sys
from pathlib import Path

sys.path.insert(0, os.environ["REPO"] + "/src")  # -I ignores PYTHONPATH
from architekton import classifier, config  # noqa: E402,F401

marker = Path(os.environ["WORK"]) / ".start"
plan = None
for path in Path(os.environ["JOBS_DIR"]).glob("*/plan.json"):
    if path.stat().st_mtime >= marker.stat().st_mtime:
        data = json.loads(path.read_text())
        if data["job"] == os.environ["JOB"]:
            plan = data
if plan:
    print(f"  {'id':<4}{'model':<8}{'score':>6}  title")
    for t in plan["tasks"]:
        print(f"  {t['id']:<4}{t['model']:<8}{plan['worker_scores'].get(t['id'], float('nan')):>6}  {t['title']}")
    for note in plan["worker_notes"]:
        print("  promoted:", note)
    if not plan["worker_notes"]:
        print("  no promotion needed: the planner already matched every task")

order = ("haiku", "sonnet", "opus", "fable", "mythos")
cfg = config.load()


def floor_ok(task):
    score = plan["worker_scores"].get(task["id"])
    if score is None:
        return False
    from architekton import advisor
    want = advisor.worker_tier(score, cfg["thresholds"], cfg["job"]["worker_promote_above"])
    have = classifier.get_tier_of_model(task["model"])
    return order.index(have) >= order.index(want)


print()
checks = [
    ("the job produced a plan", bool(plan)),
    ("the plan has more than one task", bool(plan) and len(plan["tasks"]) > 1),
    ("every task was scored before launch", bool(plan) and all(t["id"] in plan["worker_scores"] for t in plan["tasks"])),
    ("no worker is below the model its task calls for", bool(plan) and all(floor_ok(t) for t in plan["tasks"])),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
