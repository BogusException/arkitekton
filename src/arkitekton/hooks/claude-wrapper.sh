#!/usr/bin/env bash
# arkitekton-wrapper
# Installed as ~/bin/claude. Picks a model at session start, then execs the real claude.
# Any failure falls through to plain claude so the wrapper never blocks a session.

SELF="$(readlink -f "${BASH_SOURCE[0]}")"
BRAIN_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/arkitekton"

find_real_claude() {
  local candidate dir recorded
  if [[ -n "${AUTO_BRAIN_REAL_CLAUDE:-}" ]]; then
    echo "$AUTO_BRAIN_REAL_CLAUDE"
    return 0
  fi
  # scripts/install.sh records the target when it replaces a symlinked claude.
  if [[ -r "$BRAIN_HOME/real-claude" ]]; then
    recorded="$(<"$BRAIN_HOME/real-claude")"
    if [[ -x "$recorded" ]]; then
      echo "$recorded"
      return 0
    fi
  fi
  local IFS=:
  for dir in $PATH; do
    candidate="$dir/claude"
    [[ -x "$candidate" && ! -d "$candidate" ]] || continue
    [[ "$(readlink -f "$candidate")" == "$SELF" ]] && continue
    echo "$candidate"
    return 0
  done
  return 1
}

REAL="$(find_real_claude)" || {
  echo "arkitekton: cannot find the real claude binary" >&2
  exit 127
}

[[ "${ARKITEKTON_DISABLE:-}" == "1" ]] && exec "$REAL" "$@"

# A bare lowercase word is a subcommand (mcp, doctor, ...). Adding --model would break it.
[[ "${1:-}" =~ ^[a-z][a-z0-9-]*$ ]] && exec "$REAL" "$@"

has_explicit_model=0
is_print_mode=0
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  case "${args[i]}" in
    --model) has_explicit_model=1; explicit_model="${args[i+1]:-}" ;;
    --model=*) has_explicit_model=1; explicit_model="${args[i]#--model=}" ;;
    -p|--print) is_print_mode=1 ;;
  esac
done

if ((has_explicit_model)); then
  # The warn hook needs to know the model even when the user chose it.
  # Claude Code would have started this model too, so the savings baseline is the same model.
  [[ -n "${explicit_model:-}" ]] && export ARKITEKTON_MODEL="$explicit_model" ARKITEKTON_SOURCE="explicit" \
    ARKITEKTON_BASELINE="$explicit_model" ARKITEKTON_BASELINE_SOURCE="your --model"
  exec "$REAL" "$@"
fi

# Once a day, run the self-check and print only problems. Never blocks the session.
DOCTOR_STAMP="$BRAIN_HOME/.doctor-stamp"
if [[ -z "$(find "$DOCTOR_STAMP" -mtime -1 2>/dev/null)" ]]; then
  PYTHONPATH="$BRAIN_HOME/lib${PYTHONPATH:+:$PYTHONPATH}" python3 -m arkitekton.advisor doctor --quiet || true
  touch "$DOCTOR_STAMP" 2>/dev/null || true
fi

# Errors go to a log instead of /dev/null. A silent fall-through once hid a missing
# config/ dir for a full day. The session still starts either way.
ERR_LOG="$BRAIN_HOME/wrapper-errors.log"
err_tmp="$(mktemp 2>/dev/null)" || err_tmp=""
selection="$(PYTHONPATH="$BRAIN_HOME/lib${PYTHONPATH:+:$PYTHONPATH}" python3 -m arkitekton.advisor session-start 2>"${err_tmp:-/dev/null}")" || selection=""
if [[ -n "$err_tmp" ]]; then
  if [[ -s "$err_tmp" ]]; then
    { printf -- '--- %s cwd=%s\n' "$(date -Is)" "$PWD"; cat "$err_tmp"; } >>"$ERR_LOG" 2>/dev/null
  fi
  rm -f "$err_tmp"
fi
if [[ -z "$selection" ]] && ((! is_print_mode)); then
  echo "[arkitekton] model selection failed, starting plain claude. See $ERR_LOG" >&2
fi
if [[ -n "$selection" ]]; then
  IFS=$'\t' read -r model source baseline baseline_source <<<"$selection"
  ((is_print_mode)) || echo "[arkitekton] Starting with $model ($source)" >&2
  export ARKITEKTON_MODEL="$model" ARKITEKTON_SOURCE="$source"
  # The model Claude Code would have started, read now: /model can change settings.json mid-session.
  if [[ -n "${baseline:-}" ]]; then
    export ARKITEKTON_BASELINE="$baseline" ARKITEKTON_BASELINE_SOURCE="${baseline_source:-read at session start}"
  else
    unset ARKITEKTON_BASELINE ARKITEKTON_BASELINE_SOURCE
  fi
  exec "$REAL" --model "$model" "$@"
fi

exec "$REAL" "$@"
