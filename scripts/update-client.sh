#!/usr/bin/env bash
# Bring a user clone of the public release up to date, install it, run the self-check.
#
#   bash scripts/update-client.sh [CLONE_DIR]
#
# CLONE_DIR defaults to the clone this script lives in. If CLONE_DIR does not exist it is
# cloned from GitHub first. Each release replaces the `public` branch, so the update is a
# fetch and a hard reset, not a pull. Edits made inside the clone are discarded.
set -euo pipefail

URL="https://github.com/BogusException/arkitekton.git"

main() {
  local dir="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
  if [[ ! -d "$dir/.git" ]]; then
    echo "== cloning the public release into $dir =="
    mkdir -p "$(dirname "$dir")"
    git clone --branch public "$URL" "$dir"
  fi
  cd "$dir"
  echo "== updating $dir to the latest release =="
  # Heals clones made before the repository was renamed.
  git remote set-url origin "$URL"
  git fetch origin public
  git reset --hard origin/public
  echo "== installing =="
  bash scripts/install.sh --yes
  echo "== $(grep -m1 -o '^## \[[0-9][^]]*' CHANGELOG.md | cut -c5-) at $(git rev-parse --short HEAD) =="
  # Exit status for the caller; the installer already printed the details.
  "${ARCHITEKTON_BIN_DIR:-$HOME/bin}/architekton-doctor" --quiet
}

# The reset rewrites this file while bash is reading it. Run in a function and exit here.
main "$@"
exit $?
