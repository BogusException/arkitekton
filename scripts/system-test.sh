#!/usr/bin/env bash
# Runs the live system tests in tests/system, one after the other.
#
#   bash scripts/system-test.sh              run every test
#   bash scripts/system-test.sh master-level run one or more by name
#   bash scripts/system-test.sh --list       show the tests
#
# A test is any tests/system/NAME.sh. It exits 0 on pass. These tests make real Claude calls,
# so they take time and cost a little. The unit tests (dev-test.sh) do not.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIR="$REPO/tests/system"

names=()
if [[ "${1:-}" == "--list" ]]; then
  for f in "$DIR"/*.sh; do basename "$f" .sh; done
  exit 0
elif [[ $# -gt 0 ]]; then
  names=("$@")
else
  for f in "$DIR"/*.sh; do names+=("$(basename "$f" .sh)"); done
fi

echo "== self-check =="
PYTHONPATH="$REPO/src" python3 -m architekton.advisor doctor || { echo "system-test: fix the FAIL lines first." >&2; exit 1; }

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
