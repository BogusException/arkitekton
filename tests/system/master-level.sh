#!/usr/bin/env bash
# System test: does the planner (master) move its own level to fit the job?
#
#   bash scripts/system-test.sh master-level     (or run this file directly)
#
# The planner starts at one model (START below). arkitekton scores the job text and moves
# the planner up or down. Two jobs are planned at the same time with no workers
# (`run --plan-only`): one trivial and one hard. The job texts name no model. The test checks:
#   - the trivial job moved the planner DOWN from the start model
#   - the hard job moved the planner UP from the start model
#   - the two jobs got different planner models
#   - each plan has at least one task and records the start model and the job score
# Live Claude calls: about 60 seconds, well under $1. The start model is sonnet so that both
# directions are possible. Try START=opus to see the hard job keep it and the easy one drop.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
JOBS_DIR="$CLAUDE_DIR/architekton/jobs"
START="${START:-sonnet}"

EASY='Rename the variable foo to bar in utils.py and fix the typo in the README.'
HARD='Design and implement a distributed lock manager with fencing tokens. Prove its safety under network partitions and clock skew, refactor the architecture across all modules to support it, and write a threat model and a migration plan for existing users. Keep the plan to at most five tasks.'

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/.claude"
printf '{"job":{"orchestrator_model":"%s"}}\n' "$START" >"$WORK/.claude/architekton.json"
touch "$WORK/.start"

run_plan() {  # name, job text
  local started=$SECONDS
  (cd "$WORK" && timeout 110 python3 "$REPO/src/architekton/advisor.py" run --plan-only "$2") >"$WORK/$1.out" 2>&1 || echo "exit $?" >>"$WORK/$1.out"
  echo $((SECONDS - started)) >"$WORK/$1.secs"
}

echo "planner starts at: $START"
echo "planning both jobs at once..."
run_plan easy "$EASY" &
run_plan hard "$HARD" &
wait

for name in easy hard; do
  echo
  echo "--- $name job ---"
  cat "$WORK/$name.out"
done

echo
echo "== what it cost (USD): both planners =="
PYTHONPATH="$REPO/src" python3 -m architekton.advisor costs "$(basename "$WORK")"

echo
echo "== checking the planner's decisions =="
WORK="$WORK" EASY="$EASY" HARD="$HARD" START="$START" JOBS_DIR="$JOBS_DIR" python3 -I - <<'PY'
import json, os, sys
from pathlib import Path

work = Path(os.environ["WORK"])
start_marker = work / ".start"
plans = {}
for path in Path(os.environ["JOBS_DIR"]).glob("*/plan.json"):
    if path.stat().st_mtime >= start_marker.stat().st_mtime:
        data = json.loads(path.read_text())
        plans[data["job"]] = data

order = ["haiku", "sonnet", "opus", "fable", "mythos"]
def tier(model):
    return next((t for t in reversed(order) if t in (model or "").lower()), None)

rows = []
for name, job in (("easy", os.environ["EASY"]), ("hard", os.environ["HARD"])):
    plan = plans.get(job)
    secs = (work / f"{name}.secs").read_text().strip() if (work / f"{name}.secs").exists() else "?"
    rows.append((name, plan, secs))

print(f"  {'job':<6}{'start':<8}{'planner':<9}{'score':<7}{'tasks':<6}{'secs':<5}")
for name, plan, secs in rows:
    if plan:
        print(f"  {name:<6}{plan['orchestrator_start']:<8}{plan['orchestrator_model']:<9}{plan['orchestrator_score']:<7}{len(plan['tasks']):<6}{secs:<5}")
    else:
        print(f"  {name:<6}no plan.json written")
print()

easy, hard = rows[0][1], rows[1][1]
ok_plans = bool(easy and hard)
start_idx = order.index(tier(os.environ["START"])) if tier(os.environ["START"]) else None
def idx(plan): return order.index(tier(plan["orchestrator_model"])) if ok_plans and tier(plan["orchestrator_model"]) else None

checks = [
    ("both jobs produced a plan", ok_plans),
    ("easy job moved the planner DOWN", ok_plans and idx(easy) is not None and idx(easy) < start_idx),
    ("hard job moved the planner UP", ok_plans and idx(hard) is not None and idx(hard) > start_idx),
    ("the two jobs got different planner models", ok_plans and easy["orchestrator_model"] != hard["orchestrator_model"]),
    ("each plan has tasks and a recorded score", ok_plans and all(p["tasks"] and p["orchestrator_score"] is not None for p in (easy, hard))),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
