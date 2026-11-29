#!/usr/bin/env bash
# Installs architekton: package + hook into ~/.claude/architekton, wrapper into ~/bin/claude,
# hook registration in ~/.claude/settings.json. Safe to re-run.
#
# Flags:
#   --yes / -y                skip all prompts, accept defaults
#   --force / -f              overwrite an unrecognised wrapper (backs it up first)
#   ARCHITEKTON_NONINTERACTIVE=1   same as --yes via environment
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
BRAIN_HOME="$CLAUDE_DIR/architekton"
BIN_DIR="${ARCHITEKTON_BIN_DIR:-$HOME/bin}"
WRAPPER="$BIN_DIR/claude"
HOOK="$BRAIN_HOME/lib/architekton/hooks/architekton-warn.sh"
JOURNAL_HOOK="$BRAIN_HOME/lib/architekton/hooks/cost-journal.sh"
SETTINGS="$CLAUDE_DIR/settings.json"
MARKER="# architekton-wrapper"

# Interactive mode: disabled by env var or --yes/-y flag.
INTERACTIVE=1
FORCE=0
[[ "${ARCHITEKTON_NONINTERACTIVE:-0}" == "1" ]] && INTERACTIVE=0
for _arg in "$@"; do
  [[ "$_arg" == "--yes"   || "$_arg" == "-y" ]] && INTERACTIVE=0
  [[ "$_arg" == "--force" || "$_arg" == "-f" ]] && FORCE=1
done

die() { echo "scripts/install.sh: $*" >&2; exit 1; }

# ask PROMPT DEFAULT -- prints "y" or "n". DEFAULT must be Y or N (uppercase).
ask() {
  local prompt="$1" default="${2:-Y}" yn
  if [[ "$INTERACTIVE" == "0" ]]; then
    printf '%s\n' "${default,,}"
    return
  fi
  printf '%s [%s]: ' "$prompt" "$default" >/dev/tty
  read -r yn </dev/tty 2>/dev/null || { printf '%s\n' "${default,,}"; return; }
  yn="${yn:-$default}"
  printf '%s\n' "${yn:0:1}" | tr '[:upper:]' '[:lower:]'
}

# 0. Detect existing install.
if [[ -d "$BRAIN_HOME/lib/architekton" ]]; then
  echo "=== architekton is already installed -- reinstalling ==="
else
  echo "=== Installing architekton ==="
fi
echo ""

# 1. Prerequisites.
echo "=== Checking prerequisites ==="
_prereq_ok=1

if command -v python3 >/dev/null 2>&1; then
  echo "  OK:      $(python3 --version 2>&1)"
else
  echo "  MISSING: python3  (required -- install Python 3.9+)"
  _prereq_ok=0
fi

if command -v jq >/dev/null 2>&1; then
  echo "  OK:      jq $(jq --version 2>&1)"
else
  echo "  MISSING: jq  (required -- install via package manager)"
  _prereq_ok=0
fi

# The wrapper only works when BIN_DIR comes before every other directory holding a claude.
_path_ok=0
_seen_other_claude=0
IFS=':' read -ra _path_parts <<< "$PATH"
for _p in "${_path_parts[@]}"; do
  # Expand leading ~ so we match both ~/bin and /home/user/bin forms.
  _p_expanded="${_p/#\~/$HOME}"
  if [[ "$_p_expanded" == "$BIN_DIR" ]]; then
    [[ "$_seen_other_claude" == "0" ]] && _path_ok=1
    break
  fi
  [[ -x "$_p_expanded/claude" && ! -d "$_p_expanded/claude" ]] && _seen_other_claude=1
done
if [[ "$_path_ok" == "1" ]]; then
  echo "  OK:      $BIN_DIR comes before any other claude in PATH"
else
  echo "  WARNING: $BIN_DIR is missing from PATH or comes after another claude -- the wrapper will not intercept 'claude'."
  _path_line="export PATH=\"$BIN_DIR:\$PATH\""
  # Detect shell profile in preference order.
  _profile=""
  [[ -f "$HOME/.bashrc"  ]] && _profile="$HOME/.bashrc"
  [[ -z "$_profile" && -f "$HOME/.zshrc"   ]] && _profile="$HOME/.zshrc"
  [[ -z "$_profile" && -f "$HOME/.profile" ]] && _profile="$HOME/.profile"
  if grep -qF "$_path_line" "$_profile" 2>/dev/null; then
    echo "  already in $_profile -- reload shell or run: source $_profile"
  elif [[ -n "$_profile" ]]; then
    # --yes accepts the default (Y), so a non-interactive install fixes PATH too.
    _add=$(ask "  Add '$_path_line' to $_profile?" "Y")
    if [[ "$_add" == "y" ]]; then
      printf '\n# architekton: put wrapper before system claude\n%s\n' "$_path_line" >> "$_profile"
      echo "  added -- reload with:  source $_profile"
    else
      echo "  Add manually:  echo '$_path_line' >> $_profile && source $_profile"
    fi
  else
    echo "  Add to your shell profile:  $_path_line"
  fi
fi

[[ "$_prereq_ok" == "1" ]] || die "Missing prerequisites above. Install them and re-run."
echo ""

# Verified copy into backups/ beside the file. Symlinks are saved as absolute links
# so the backup still resolves.
backup_file() {
  local target="$1" dir name backup
  dir="$(dirname "$target")/backups"
  name="$(basename "$target").$(date +%Y%m%d-%H%M%S-%N).bak"
  backup="$dir/$name"
  mkdir -p "$dir"
  chmod 700 "$dir"
  if [[ -L "$target" ]]; then
    ln -s "$(readlink -f "$target")" "$backup"
    [[ "$(readlink "$backup")" == "$(readlink -f "$target")" ]] || die "backup verification failed for $target"
  else
    cp -a "$target" "$backup"
    cmp -s "$target" "$backup" || die "backup verification failed for $target"
  fi
  echo "backed up $target -> $backup"
}

# 1. Refuse before changing anything if the wrapper slot holds something we cannot account for.
_is_known_wrapper() { grep -qF "$MARKER" "$1" 2>/dev/null || grep -qF "# auto-brain-wrapper" "$1" 2>/dev/null; }
if [[ -e "$WRAPPER" || -L "$WRAPPER" ]] && ! _is_known_wrapper "$WRAPPER" && [[ ! -L "$WRAPPER" ]]; then
  if [[ "$FORCE" == "1" ]]; then
    echo "WARNING: $WRAPPER exists and is not a known architekton wrapper. --force: backing it up and replacing it." >&2
    backup_file "$WRAPPER"
    rm "$WRAPPER"
  else
    die "$WRAPPER exists and is not an architekton wrapper. Run 'python3 scripts/preflight.py --detect' to identify it, then either move it, set ARCHITEKTON_BIN_DIR, or re-run with --force to overwrite it."
  fi
fi
if [[ -s "$SETTINGS" ]]; then
  jq empty "$SETTINGS" 2>/dev/null || die "$SETTINGS is not valid JSON. Fix it first."
fi

# 2. Package and hook.
mkdir -p "$BRAIN_HOME/lib"
rm -rf "$BRAIN_HOME/lib/architekton"
cp -r "$REPO/src/architekton" "$BRAIN_HOME/lib/architekton"
find "$BRAIN_HOME/lib/architekton" -name __pycache__ -prune -exec rm -rf {} +
# schema_validator.py and config.py resolve config/ relative to lib/, so it must ship beside it.
rm -rf "$BRAIN_HOME/config"
cp -r "$REPO/config" "$BRAIN_HOME/config"
chmod +x "$HOOK"

# 3. Global config. Never overwrite a user's edits.
if [[ ! -e "$BRAIN_HOME/config.json" ]]; then
  cp "$REPO/config/.defaults/global.json" "$BRAIN_HOME/config.json"
  echo "wrote $BRAIN_HOME/config.json"
elif grep -q '"default_model": "sonnet"' "$BRAIN_HOME/config.json"; then
  # Releases before 0.7.0 wrote default_model: sonnet. That pinned every session and switched
  # the automatic choice off. Clear it. A different value is the user's own and stays.
  PYTHONPATH="$REPO/src" python3 -m architekton.advisor config unset default_model >/dev/null \
    && echo "cleared the old default_model: sonnet pin (automatic model choice is on)"
fi

# 4. Wrapper. A symlinked claude is replaced, so remember where it pointed.
mkdir -p "$BIN_DIR"
if [[ -L "$WRAPPER" ]]; then
  readlink -f "$WRAPPER" >"$BRAIN_HOME/real-claude"
  backup_file "$WRAPPER"
  rm "$WRAPPER"
elif [[ -e "$WRAPPER" ]]; then
  rm "$WRAPPER"
fi
cp "$REPO/src/architekton/hooks/claude-wrapper.sh" "$WRAPPER"
chmod +x "$WRAPPER"

# 4b. architekton-configure: a convenience command for editing your config.
#     This is the only way to open the config editor after a system install.
#     (The TUI is not on PATH otherwise; it lives inside the installed package.)
CONFIGURE_CMD="$BIN_DIR/architekton-configure"
printf '%s\n' '#!/usr/bin/env bash
# architekton-configure -- open the interactive architekton config editor.
# Installed by scripts/install.sh. Remove with scripts/uninstall.sh.
BRAIN_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/architekton"
PYTHONPATH="$BRAIN_HOME/lib${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m architekton.advisor configure "$@"' >"$CONFIGURE_CMD"
chmod +x "$CONFIGURE_CMD"
echo "wrote $CONFIGURE_CMD"

# 4c. arkitekton-doctor: checks that the wrapper, hooks, config and journal work.
DOCTOR_CMD="$BIN_DIR/arkitekton-doctor"
rm -f "$BIN_DIR/architekton-doctor"   # old misspelled name
printf '%s\n' '#!/usr/bin/env bash
# arkitekton-doctor -- check that architekton will work. Installed by scripts/install.sh.
BRAIN_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/architekton"
PYTHONPATH="$BRAIN_HOME/lib${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m architekton.advisor doctor "$@"' >"$DOCTOR_CMD"
chmod +x "$DOCTOR_CMD"
echo "wrote $DOCTOR_CMD"

# 5. Register the UserPromptSubmit hook.
if [[ ! -e "$SETTINGS" ]]; then
  mkdir -p "$CLAUDE_DIR"
  echo '{}' >"$SETTINGS"
fi
if jq -e --arg command "$HOOK" 'any(.hooks.UserPromptSubmit[]?.hooks[]?; .command == $command)' "$SETTINGS" >/dev/null; then
  echo "hook already registered in $SETTINGS"
else
  backup_file "$SETTINGS"
  updated="$(jq --arg command "$HOOK" '
    .hooks //= {} | .hooks.UserPromptSubmit //= []
    | .hooks.UserPromptSubmit += [{"hooks": [{"type": "command", "command": $command, "timeout": 10}]}]
  ' "$SETTINGS")"
  # Redirect into the existing file so its mode and ownership stay as they were.
  printf '%s\n' "$updated" >"$SETTINGS"
fi

# 6. Register the Stop hook (cost journal).
chmod +x "$JOURNAL_HOOK"
if jq -e --arg command "$JOURNAL_HOOK" 'any(.hooks.Stop[]?.hooks[]?; .command == $command)' "$SETTINGS" >/dev/null 2>&1; then
  echo "journal hook already registered in $SETTINGS"
else
  backup_file "$SETTINGS"
  updated="$(jq --arg command "$JOURNAL_HOOK" '
    .hooks //= {} | .hooks.Stop //= []
    | .hooks.Stop += [{"hooks": [{"type": "command", "command": $command, "timeout": 15}]}]
  ' "$SETTINGS")"
  printf '%s\n' "$updated" >"$SETTINGS"
fi

# 6b. Register the same hook for SessionEnd. It records the final totals and, with
# savings.report set to "session", prints the savings line once.
if jq -e --arg command "$JOURNAL_HOOK" 'any(.hooks.SessionEnd[]?.hooks[]?; .command == $command)' "$SETTINGS" >/dev/null 2>&1; then
  echo "session-end hook already registered in $SETTINGS"
else
  backup_file "$SETTINGS"
  updated="$(jq --arg command "$JOURNAL_HOOK" '
    .hooks //= {} | .hooks.SessionEnd //= []
    | .hooks.SessionEnd += [{"hooks": [{"type": "command", "command": $command, "timeout": 15}]}]
  ' "$SETTINGS")"
  printf '%s\n' "$updated" >"$SETTINGS"
fi

# 7. Skill installation (optional).
SKILL_SRC="$REPO/skills/architekton"
SKILL_DEST="$CLAUDE_DIR/skills/architekton"

if [[ -d "$SKILL_SRC" ]]; then
  echo ""
  echo "=== Optional: /architekton skill ==="
  echo "  The /architekton skill adds a /architekton slash command for the job runner."
  echo "  You can also allow the AI model to suggest it proactively (default: off)."
  echo ""
  _install_skill=$(ask "Install the /architekton skill to $SKILL_DEST?" "Y")
  if [[ "$_install_skill" == "y" ]]; then
    mkdir -p "$SKILL_DEST"
    cp -r "$SKILL_SRC"/. "$SKILL_DEST/"
    chmod +x "$SKILL_DEST/architekton.sh"
    _allow_model=$(ask "Allow the AI model to suggest the job runner proactively?" "N")
    if [[ "$_allow_model" == "y" ]]; then
      sed -i 's/^disable-model-invocation: true/disable-model-invocation: false/' "$SKILL_DEST/SKILL.md"
      echo "  set: model-invocable -- AI can suggest /architekton when appropriate"
    else
      echo "  set: user-only -- invoke with /architekton run \"...\""
    fi
    echo "  installed: $SKILL_DEST"
  else
    echo "  skipped skill install"
  fi
fi

# 8. Mod installation (architekton-warn: in-process warn hook via Claude Code mods API).
MOD_SRC="$REPO/src/mod"
MOD_DEST="$BRAIN_HOME/mods"

mkdir -p "$MOD_DEST/.claude-plugin"
cp -r "$MOD_SRC/architekton-warn" "$MOD_DEST/"
cp "$MOD_SRC/marketplace.json" "$MOD_DEST/.claude-plugin/marketplace.json"

_marketplace_registered=0
if claude plugin marketplace list 2>/dev/null | grep -q "architekton"; then
  _marketplace_registered=1
fi
if [[ "$_marketplace_registered" == "0" ]]; then
  claude plugin marketplace add "$MOD_DEST" 2>/dev/null && _marketplace_registered=1 || true
fi

_mod_installed=0
if claude plugin list 2>/dev/null | grep -q "architekton-warn"; then
  _mod_installed=1
fi
if [[ "$_mod_installed" == "0" && "$_marketplace_registered" == "1" ]]; then
  claude plugin install architekton-warn@architekton 2>/dev/null && _mod_installed=1 || true
fi

if [[ "$_mod_installed" == "1" ]]; then
  echo "mod installed: architekton-warn (restart Claude Code to activate)"
else
  echo "mod: could not auto-install -- run: claude plugin install architekton-warn@architekton"
fi

# Smoke test: the installed tree must be able to select a model on its own.
if ! (cd "$(mktemp -d)" && PYTHONPATH="$BRAIN_HOME/lib" python3 -S -m architekton.advisor session-start >/dev/null 2>&1); then
  # -S skips site-packages so an active venv's editable install cannot mask a broken tree.
  echo "error: installed tree failed 'advisor session-start'. Run:" >&2
  echo "       PYTHONPATH=$BRAIN_HOME/lib python3 -S -m architekton.advisor session-start" >&2
  exit 1
fi

echo ""
echo "=== arkitekton-doctor ==="
"$DOCTOR_CMD" || echo "  (fix the FAIL lines above, then run: arkitekton-doctor)"
echo ""
echo "installed. wrapper: $WRAPPER, hook: $HOOK, journal: $JOURNAL_HOOK"
_resolved="$(command -v claude 2>/dev/null || true)"
if [[ -z "$_resolved" ]]; then
  echo "warning: 'claude' not found on PATH. Reload your shell profile and verify." >&2
elif [[ "$_resolved" != "$WRAPPER" ]]; then
  echo "warning: 'claude' resolves to $_resolved, not $WRAPPER." >&2
  echo "         $BIN_DIR must come before $(dirname "$_resolved") in PATH." >&2
fi
