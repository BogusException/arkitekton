#!/usr/bin/env bash
# System test: can cost and savings be kept up to date after every turn, cheaply?
#
#   bash scripts/system-test.sh savings-per-turn
#
# Runs one real two-turn session on Haiku, the way a user does (`claude`, then `claude --resume`).
# After each turn it checks what the Stop hook recorded:
#   - one row for the session, not one row per turn
#   - the row's turns and cost grow from turn 1 to turn 2
#   - the state file the statusline reads exists, and agrees with the row
#   - the hook's own update time stays under 1 second
# It prints the dollars spent and the dollars saved against the baseline model after each turn.
# This is the measurement behind the default `savings.report: turn`.
# Live Claude calls: about 30 seconds, a few cents.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
DB="$CLAUDE_DIR/architekton/sessions.db"
STATE_DIR="$CLAUDE_DIR/architekton/state"
SID="$(python3 -c 'import uuid;print(uuid.uuid4())')"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

snapshot() {  # label -> prints rows, turns, cost, saved, hook seconds for this session
  python3 -I - "$DB" "$STATE_DIR" "$SID" "$1" <<'PY'
import json, sqlite3, sys, time
from pathlib import Path
db, state_dir, sid, label = sys.argv[1:5]
rows = []
for _ in range(10):  # the hook can finish a moment after claude exits
    con = sqlite3.connect(db)
    rows = con.execute("SELECT turns, cost_actual_usd, cost_baseline_usd FROM sessions WHERE session_id = ?", (sid,)).fetchall()
    con.close()
    state = Path(state_dir) / f"session-{sid}.json"
    if rows and state.exists():
        break
    time.sleep(0.5)
state = json.loads(state.read_text()) if state.exists() else {}
out = {"label": label, "rows": len(rows)}
if rows:
    turns, actual, base = rows[0]
    out.update(turns=turns, actual=actual, baseline=base, saved=base - actual,
               state_saved=state.get("saved_usd"), hook_seconds=state.get("update_seconds"))
print(json.dumps(out))
PY
}

echo "session $SID"
echo
echo "== turn 1 =="
(cd "$WORK" && claude --print --model haiku --session-id "$SID" -p "Reply with the single word: one") || true
t1="$(snapshot turn1)"
echo "$t1"

echo
echo "== turn 2 =="
(cd "$WORK" && claude --print --model haiku --resume "$SID" -p "Reply with the single word: two") || true
t2="$(snapshot turn2)"
echo "$t2"

echo
echo "== USD after each turn =="
python3 -I - "$t1" "$t2" <<'PY'
import json, sys
for raw in sys.argv[1:]:
    d = json.loads(raw)
    if d["rows"]:
        print(f"  {d['label']}: spent ${d['actual']:.4f}   same tokens at baseline ${d['baseline']:.4f}   saved ${d['saved']:.4f}   hook update {d['hook_seconds']} s")
    else:
        print(f"  {d['label']}: no row recorded")
PY

echo
echo "== checks =="
python3 -I - "$t1" "$t2" <<'PY'
import json, sys
a, b = (json.loads(x) for x in sys.argv[1:3])
have = a["rows"] == 1 and b["rows"] == 1
checks = [
    ("turn 1 recorded one row for the session", a["rows"] == 1),
    ("turn 2 updated that row, not added another", b["rows"] == 1),
    ("turns grew", have and b["turns"] > a["turns"]),
    ("cost grew", have and b["actual"] > a["actual"]),
    ("the statusline state file agrees with the row", have and abs((b["state_saved"] or 0) - b["saved"]) < 0.001),
    ("each hook update took under 1 second", have and all((d["hook_seconds"] or 99) < 1.0 for d in (a, b))),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
