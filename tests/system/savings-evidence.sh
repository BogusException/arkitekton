#!/usr/bin/env bash
# System test: is the "saved $N" claim backed by evidence you can check?
#
#   bash scripts/system-test.sh savings-evidence
#
# Runs the same prompt twice for real: once the static way (every session on the baseline
# model, sonnet here) and once on a cheaper model (haiku). Claude Code reports the true cost of
# each run itself (total_cost_usd), so the checks do not trust arkitekton's own numbers:
#   1. arkitekton's "spent" for the cheap run matches what Claude Code charged for it
#   2. arkitekton's "at baseline" figure for the cheap run predicts what the static run really cost
#   3. the static run really cost more than the cheap run
# The same figures come from `/arkitekton report-savings --session ID` inside any session.
# Live Claude calls: about 20 seconds, a few cents.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PYTHONPATH="$REPO/src${PYTHONPATH:+:$PYTHONPATH}"
BASELINE="sonnet"
CHEAP="haiku"
PROMPT="Explain in four sentences what a hash table is."
WORK="$(mktemp -d)"
# The runs write their transcripts under ~/.claude, so the work folder stays empty.
trap 'rmdir "$WORK" 2>/dev/null || true' EXIT

run() {  # model -> prints "session_id total_cost_usd" from Claude Code's own JSON result
  local sid; sid="$(python3 -c 'import uuid;print(uuid.uuid4())')"
  (cd "$WORK" && claude --print --output-format json --model "$1" --session-id "$sid" -p "$PROMPT") \
    | python3 -I -c "import json,sys;print('$sid', json.load(sys.stdin)['total_cost_usd'])"
}

read -r STATIC_SID STATIC_COST < <(run "$BASELINE")
read -r CHEAP_SID CHEAP_COST < <(run "$CHEAP")

echo "== evidence: the report for the $CHEAP run, priced against $BASELINE =="
REPORT="$(python3 -m arkitekton.advisor report-savings --session "$CHEAP_SID" --baseline "$BASELINE")"
echo "$REPORT"

python3 -I - "$REPORT" "$STATIC_COST" "$CHEAP_COST" "$BASELINE" "$CHEAP" <<'PY'
import re, sys
report, static_cost, cheap_cost, baseline, cheap = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], sys.argv[5]
total = next((l for l in report.splitlines() if l.startswith("TOTAL")), "")
dollars = [float(x) for x in re.findall(r"\$(-?\d+\.\d+)", total)]
if len(dollars) < 3:
    print("FAIL  the report has no TOTAL row"); sys.exit(1)
spent, at_baseline, saved = dollars[:3]
print()
print(f"  {'':<42}{'USD':>10}")
print(f"  {'static ' + baseline + ' run, charged by Claude Code':<42}{static_cost:>10.4f}")
print(f"  {cheap + ' run, charged by Claude Code':<42}{cheap_cost:>10.4f}")
print(f"  {cheap + ' run, arkitekton spent':<42}{spent:>10.4f}")
print(f"  {cheap + ' run, arkitekton at ' + baseline:<42}{at_baseline:>10.4f}")
print(f"  {'arkitekton saved':<42}{saved:>10.4f}")
print(f"  {'really saved (static - cheap)':<42}{static_cost - cheap_cost:>10.4f}")
print()
def close(a, b, tolerance):
    return abs(a - b) <= tolerance * b
checks = [
    (f"arkitekton's spent matches the {cheap} charge (within 10%)", close(spent, cheap_cost, 0.10)),
    (f"arkitekton's at-{baseline} figure predicts the real static run (within 20%)", close(at_baseline, static_cost, 0.20)),
    (f"the static {baseline} run cost more than the {cheap} run", static_cost > cheap_cost),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
