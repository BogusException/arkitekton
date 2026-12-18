#!/usr/bin/env bash
# Bring a user clone of arkitekton up to date, install it, run the self-check.
#
#   bash scripts/update-client.sh [CLONE_DIR]
#
# What happens, in order:
#   1. First run only: `git clone` downloads the release from GitHub (branch "public") into
#      CLONE_DIR. CLONE_DIR defaults to the clone this script lives in, normally ~/Apps/arkitekton.
#   2. Every run: `git fetch`, then a hard reset makes the clone match that branch exactly.
#      Each release replaces the `public` branch, so a pull would fail. Edits inside the clone are lost.
#   3. `scripts/install.sh --yes` copies the package, hooks, wrapper, skill and commands out of the
#      clone into ~/.claude and ~/bin and registers the hooks. That script lists everything it writes.
#   4. `arkitekton-doctor` checks the result. This script exits with the doctor's status.
# Afterwards, start a new `claude` session. `/arkitekton about` then shows what is live.
#
# Environment (developers only): ARKITEKTON_URL and ARKITEKTON_BRANCH change the source, for
# example to the local repo and its main branch. ship.sh --quick sets them.
set -euo pipefail

URL="${ARKITEKTON_URL:-https://github.com/BogusException/arkitekton.git}"
BRANCH="${ARKITEKTON_BRANCH:-public}"

main() {
  local dir="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
  if [[ ! -d "$dir/.git" ]]; then
    echo "== cloning the public release into $dir =="
    mkdir -p "$(dirname "$dir")"
    git clone --branch "$BRANCH" "$URL" "$dir"
  fi
  cd "$dir"
  echo "== updating $dir to the latest release =="
  # Heals clones made before the repository was renamed.
  git remote set-url origin "$URL"
  git fetch origin "$BRANCH"
  git reset --hard "origin/$BRANCH"
  echo "== installing =="
  # The clone's local branch keeps its first name after a switch, so tell the installer the real source.
  ARKITEKTON_BRANCH="$BRANCH" bash scripts/install.sh --yes
  echo "== installed $(cat "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/arkitekton/VERSION" 2>/dev/null || echo unknown) from $BRANCH =="
  # Exit status for the caller; the installer already printed the details.
  "${ARKITEKTON_BIN_DIR:-$HOME/bin}/arkitekton-doctor" --quiet
}

# The reset rewrites this file while bash is reading it. Run in a function and exit here.
main "$@"
exit $?
