#!/usr/bin/env bash
# Thin CLI wrapper for the arkitekton advisor.
# Sets PYTHONPATH to the installed package location, then delegates to the advisor.
# Used by the /arkitekton skill and can be called directly.
export PYTHONPATH="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/arkitekton/lib${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m arkitekton.advisor "$@"
