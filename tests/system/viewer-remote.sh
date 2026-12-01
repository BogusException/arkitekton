#!/usr/bin/env bash
# System test: the data viewer reads another machine's data over real ssh.
#
#   bash scripts/system-test.sh --host HOST viewer-remote
#
# Run it on a machine that is not HOST, with HOST an ssh name that works without a password.
# It builds the dashboard from HOST's arkitekton data and checks the page holds sessions.
# With no --host it skips (and passes), because there is nothing to connect to.
# No Claude calls and no cost. About 5 seconds.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HOST="${ST_HOST:-}"
if [[ -z "$HOST" ]]; then
  echo "SKIP  no --host given. Example: bash scripts/system-test.sh --host otherbox viewer-remote"
  exit 0
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "== ssh to $HOST =="
ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" true || { echo "FAIL  ssh $HOST needs a password or is unreachable"; exit 1; }

echo "== building the dashboard from $HOST =="
python3 "$REPO/reports/ark_viewer.py" --host "$HOST" --output "$WORK/viewer.html" | tee "$WORK/out.txt"

echo
echo "== checks =="
python3 -I - "$WORK/out.txt" "$WORK/viewer.html" <<'PY'
import re, sys
out = open(sys.argv[1]).read()
page = open(sys.argv[2]).read()
sessions = re.search(r"(\d+) sessions", out)
checks = [
    ("the page was written", len(page) > 10_000),
    ("it names the remote host", "from host" in out),
    ("it holds at least one session", bool(sessions) and int(sessions.group(1)) > 0),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
