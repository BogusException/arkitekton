#!/usr/bin/env bash
# System test: a machine installed under the old name (0.8.0, "architekton") upgrades cleanly.
#
#   bash scripts/system-test.sh rename-migration
#
# Installs the 0.8.0 release into a throwaway HOME, adds some user data, then installs this
# checkout over it. Checks that the data folder moved with its contents, the old hooks, skill and
# commands are gone, the new ones are in place, and the doctor commands exist under the new name.
# No Claude calls and no cost. Needs network access to clone the 0.8.0 tag. About 15 seconds.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OLD_TAG="v0.8.0"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export HOME="$WORK/home"
mkdir -p "$HOME/.claude" "$HOME/bin"
echo '{}' > "$HOME/.claude/settings.json"
unset CLAUDE_CONFIG_DIR ARKITEKTON_BIN_DIR ARCHITEKTON_BIN_DIR

echo "== installing $OLD_TAG under the old name =="
git -c advice.detachedHead=false clone -q --depth 1 --branch "$OLD_TAG" https://github.com/BogusException/arkitekton.git "$WORK/old"
ARCHITEKTON_BIN_DIR="$HOME/bin" bash "$WORK/old/scripts/install.sh" --yes > "$WORK/old-install.log" 2>&1 || true
[[ -d "$HOME/.claude/architekton" ]] || { echo "FAIL  the old install did not create ~/.claude/architekton"; cat "$WORK/old-install.log"; exit 1; }
echo '{"backup_keep": 7}' > "$HOME/.claude/architekton/config.json"
echo 'user data' > "$HOME/.claude/architekton/sessions.db"

echo "== installing this checkout over it =="
ARKITEKTON_BIN_DIR="$HOME/bin" bash "$REPO/scripts/install.sh" --yes > "$WORK/new-install.log" 2>&1 || true
grep -E "Migrating|moved|removed" "$WORK/new-install.log" || true

echo
echo "== checks =="
python3 -I - "$HOME" <<'PY'
import json, os, sys
from pathlib import Path

home = Path(sys.argv[1])
claude = home / ".claude"
settings = json.loads((claude / "settings.json").read_text())
commands = [h.get("command", "") for groups in settings.get("hooks", {}).values() for g in groups for h in g.get("hooks", [])]
wrapper = (home / "bin" / "claude").read_text(errors="replace")[:400]
config_path = claude / "arkitekton" / "config.json"

checks = [
    ("data folder moved to ~/.claude/arkitekton", (claude / "arkitekton").is_dir() and not (claude / "architekton").exists()),
    ("config kept its contents", config_path.exists() and json.loads(config_path.read_text()).get("backup_keep") == 7),
    ("history kept (sessions.db)", (claude / "arkitekton" / "sessions.db").read_text() == "user data\n"),
    ("new package installed", (claude / "arkitekton" / "lib" / "arkitekton" / "advisor.py").exists()),
    ("old package folder gone", not (claude / "arkitekton" / "lib" / "architekton").exists()),
    ("settings.json hooks all point at the new path", bool(commands) and not any("/architekton/" in c for c in commands) and any("/arkitekton/" in c for c in commands)),
    ("Stop, SessionEnd and prompt hooks registered", all(any("/arkitekton/" in h.get("command", "") for g in settings["hooks"].get(ev, []) for h in g.get("hooks", [])) for ev in ("Stop", "SessionEnd", "UserPromptSubmit"))),
    ("wrapper carries the new marker", "arkitekton-wrapper" in wrapper),
    ("arkitekton-doctor installed, old doctor gone", (home / "bin" / "arkitekton-doctor").exists() and not (home / "bin" / "architekton-doctor").exists()),
    ("arkitekton-configure installed, old one gone", (home / "bin" / "arkitekton-configure").exists() and not (home / "bin" / "architekton-configure").exists()),
    ("arkitekton command installed", (home / "bin" / "arkitekton").exists()),
    ("no entry left that points at the old folder", "/architekton/" not in json.dumps(settings)),
    ("old skill folder gone", not (claude / "skills" / "architekton").exists()),
]
for label, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {label}")
sys.exit(0 if all(ok for _, ok in checks) else 1)
PY
