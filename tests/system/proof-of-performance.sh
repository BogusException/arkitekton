#!/usr/bin/env bash
# System test: the user-facing proof (`arkitekton proof`) works end to end and holds up.
#
#   bash scripts/system-test.sh proof-of-performance
#
# Runs three tasks on the baseline model (sonnet) and on haiku, lean, with real charges from
# Claude Code. It checks:
#   1. every run returned a charge (no silent $0 rows)
#   2. haiku cost less than sonnet in total
#   3. haiku answered every checked task correctly, so the saving cost no quality
#   4. arkitekton's projection of the sonnet cost, made from the haiku sessions, is within 50%
#      (lean sessions are small, so output length differs between models) of what the real sonnet runs cost
# Live Claude calls: about 40 seconds, a few cents.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PYTHONPATH="$REPO/src${PYTHONPATH:+:$PYTHONPATH}"

OUT="$(python3 -m arkitekton.advisor proof --yes --lean --baseline sonnet --cheap haiku --limit 3 | tee /dev/stderr)"

python3 -I - "$OUT" <<'PY'
import json, re, sys
path = re.search(r"Saved: (\S+)", sys.argv[1])
if not path:
    print("FAIL  no result file was saved"); sys.exit(1)
data = json.load(open(path.group(1)))
s = data["summary"]
rows = s["rows"]
projected = data["projected_baseline_usd"]
checks = [
    ("every run returned a charge", all(r["base_cost"] > 0 and r["cheap_cost"] > 0 for r in rows)),
    ("haiku cost less than sonnet in total", s["cheap_cost"] < s["base_cost"]),
    ("haiku answered every checked task correctly", s["checked"] > 0 and s["cheap_passed"] == s["checked"]),
    ("the projection is within 50% of the real sonnet cost", projected is not None and abs(projected - s["base_cost"]) <= 0.50 * s["base_cost"]),
]
print()
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
