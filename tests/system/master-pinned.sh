#!/usr/bin/env bash
# System test: a pinned master does not move, whatever the job.
#
#   bash scripts/system-test.sh --master opus master-pinned     (default master: opus)
#
# The counterpart of master-level. The planner is forced to one model with
# `--orchestrator-model`. A trivial job and a hard job are planned at the same time. Both must
# plan on the pinned model: arkitekton must not move it, however easy or hard the job is.
# Live Claude calls: about 60 to 90 seconds.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
JOBS_DIR="$CLAUDE_DIR/architekton/jobs"
MASTER="${ST_MASTER:-opus}"

EASY='Rename the variable foo to bar in utils.py and fix the typo in the README.'
HARD='Design and implement a distributed lock manager with fencing tokens. Prove its safety under network partitions and clock skew, refactor the architecture across all modules to support it, and write a threat model and a migration plan for existing users. Keep the plan to at most five tasks.'

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
touch "$WORK/.start"

run_plan() {
  (cd "$WORK" && timeout 110 python3 "$REPO/src/architekton/advisor.py" run --plan-only --orchestrator-model "$MASTER" "$2") >"$WORK/$1.out" 2>&1 || echo "exit $?" >>"$WORK/$1.out"
}

echo "planner pinned to: $MASTER"
run_plan easy "$EASY" &
run_plan hard "$HARD" &
wait
for name in easy hard; do echo; echo "--- $name job ---"; cat "$WORK/$name.out"; done

echo
echo "== what it cost (USD): both planners =="
PYTHONPATH="$REPO/src" python3 -m architekton.advisor costs "$(basename "$WORK")"

echo
echo "== checking that the master stayed put =="
WORK="$WORK" EASY="$EASY" HARD="$HARD" MASTER="$MASTER" JOBS_DIR="$JOBS_DIR" python3 -I - <<'PY'
import json, os, sys
from pathlib import Path

marker = Path(os.environ["WORK"]) / ".start"
plans = {}
for path in Path(os.environ["JOBS_DIR"]).glob("*/plan.json"):
    if path.stat().st_mtime >= marker.stat().st_mtime:
        data = json.loads(path.read_text())
        plans[data["job"]] = data
easy, hard = plans.get(os.environ["EASY"]), plans.get(os.environ["HARD"])
master = os.environ["MASTER"]
checks = [
    ("both jobs produced a plan", bool(easy and hard)),
    (f"easy job planned on {master}", bool(easy) and easy["orchestrator_model"] == master),
    (f"hard job planned on {master}", bool(hard) and hard["orchestrator_model"] == master),
    ("no move was recorded for either job", bool(easy and hard) and not easy["orchestrator_note"] and not hard["orchestrator_note"]),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
