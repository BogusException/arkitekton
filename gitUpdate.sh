#!/usr/bin/env bash
# gitUpdate.sh -- one command to bring everything up to date. Run from the project root.
#
#   ./gitUpdate.sh                 user clone: update to the latest release, reinstall, self-check
#   ./gitUpdate.sh "message"       dev clone: test, commit, push, publish, then update the user clone
#
# The dev clone is the one that has scripts/update-dev.sh (it is not part of the public
# release). In a dev clone this script does both jobs:
#   1. scripts/update-dev.sh     tests, commit, push to the local repo, publish to GitHub
#   2. scripts/update-client.sh  update ~/Apps/arkitekton (a user clone of GitHub) and install it,
#                                so this machine runs the release exactly as a user would.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [[ -f scripts/update-dev.sh && "$PWD" != "$HOME/Apps/"* ]]; then
  bash scripts/update-dev.sh "$@"
  bash scripts/update-client.sh "$HOME/Apps/arkitekton"
else
  bash scripts/update-client.sh "$PWD"
fi
