#!/usr/bin/env bash
# Runs the live system tests in tests/system, one after the other. See tests/README.md.
#
#   bash scripts/system-test.sh [options] [name ...]
#
#   (no name)             run every test
#   name ...              run only these tests (file names in tests/system without .sh)
#   --list                show the tests
#   --master MODEL        pin the planner (master) to MODEL. It will not move.
#   --workers N           at most N workers at once
#   --worker-model MODEL  default model for workers
#   --host HOST           an ssh name, for the tests that read another machine (viewer-remote)
#
# A test is any tests/system/NAME.sh. It exits 0 on pass and reads the options as the
# environment variables ST_MASTER, ST_WORKERS, ST_WORKER_MODEL and ST_HOST. These tests make real
# Claude calls: they take time and cost a little. Each prints the USD it spent.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIR="$REPO/tests/system"
# The tests start advisor.py from this clone. It must find its own package, not an installed one.
export PYTHONPATH="$REPO/src${PYTHONPATH:+:$PYTHONPATH}"

names=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --list) for f in "$DIR"/*.sh; do basename "$f" .sh; done; exit 0 ;;
    --master)       export ST_MASTER="${2:?--master needs a model}"; shift 2 ;;
    --workers)      export ST_WORKERS="${2:?--workers needs a number}"; shift 2 ;;
    --worker-model) export ST_WORKER_MODEL="${2:?--worker-model needs a model}"; shift 2 ;;
    --host)         export ST_HOST="${2:?--host needs an ssh name}"; shift 2 ;;
    -h|--help)      sed -n '2,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "system-test: unknown option '$1'. Try --help." >&2; exit 1 ;;
    *)  names+=("$1"); shift ;;
  esac
done
if [[ ${#names[@]} -eq 0 ]]; then
  for f in "$DIR"/*.sh; do names+=("$(basename "$f" .sh)"); done
fi

echo "== self-check =="
PYTHONPATH="$REPO/src" python3 -m arkitekton.advisor doctor || { echo "system-test: fix the FAIL lines first." >&2; exit 1; }
[[ -n "${ST_MASTER:-}" ]] && echo "forced: master = $ST_MASTER"
[[ -n "${ST_WORKERS:-}" ]] && echo "forced: at most $ST_WORKERS workers at once"
[[ -n "${ST_WORKER_MODEL:-}" ]] && echo "forced: default worker model = $ST_WORKER_MODEL"

results=()
failed=0
for name in "${names[@]}"; do
  [[ -f "$DIR/$name.sh" ]] || { echo "system-test: no such test '$name'. Try --list." >&2; exit 1; }
  echo
  echo "################ $name ################"
  started=$SECONDS
  if bash "$DIR/$name.sh"; then verdict=PASS; else verdict=FAIL; failed=1; fi
  results+=("$(printf '%-6s %-20s %3ss' "$verdict" "$name" "$((SECONDS - started))")")
done

echo
echo "================ summary ================"
printf '%s\n' "${results[@]}"
exit "$failed"
