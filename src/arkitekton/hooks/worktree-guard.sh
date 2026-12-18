#!/usr/bin/env bash
# PreToolUse hook for write-mode workers: refuse an Edit or Write outside the worker's worktree.
# The job runner sets ARKITEKTON_WORKTREE. Without it this is not a write-mode worker.

[[ -z "${ARKITEKTON_WORKTREE:-}" ]] && exit 0

# Any failure to read the request refuses the edit: a worker must not write where nobody checked.
python3 -c '
import json, os, sys
try:
    request = json.load(sys.stdin)
    tool_input = request.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not target:
        sys.exit(0)
    root = os.path.realpath(os.environ["ARKITEKTON_WORKTREE"])
    path = os.path.realpath(os.path.join(request.get("cwd") or os.getcwd(), target))
except Exception as error:
    print(f"arkitekton: edit refused, the request could not be checked ({error})", file=sys.stderr)
    sys.exit(2)
if path == root or path.startswith(root + os.sep):
    sys.exit(0)
print(f"arkitekton: edit refused. {path} is outside your worktree {root}.", file=sys.stderr)
sys.exit(2)
'
