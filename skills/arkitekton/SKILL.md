---
name: arkitekton
version: 1.0.0
description: "Model advisor and multi-agent job runner for Claude Code. /arkitekton run \"goal\" splits a goal into tasks and runs them in parallel, each on the cheapest model tier that fits (haiku for mechanical work, opus for hard reasoning). Use run on your own when a goal has 3 or more independent parts, touches many files, or needs parallel research. Do not use it for one-file edits, quick lookups, or work that needs the user mid-task. /arkitekton status shows config and session model. /arkitekton report [--days N] shows per-project spend. /arkitekton report-savings shows this session's cost against the baseline model."
argument-hint: "[run {goal} | about | status | report [--days N] | report-savings | proof [--yes] | show | set KEY VALUE | get KEY | unset KEY | doctor]"
disable-model-invocation: false
---

# /arkitekton

## Step 1: Verify installation

Run this check first:

```bash
[ -f "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/arkitekton/lib/arkitekton/__init__.py" ] \
  && echo "installed" || echo "not_installed"
```

If the output is `not_installed`:

Tell the user:
> arkitekton is not installed. Run `bash scripts/install.sh` from the arkitekton repository, then try again.
> See docs/install.md for prerequisites (python3, jq, ~/bin in PATH).

Stop here.

## Step 2: Identify command

Parse the first word of `$ARGUMENTS` to determine which subcommand to run.

| User types | Subcommand |
|------------|------------|
| `/arkitekton run Build a REST API` | `run` |
| `/arkitekton about` | `about` |
| `/arkitekton status` | `status` |
| `/arkitekton report` | `report` |
| `/arkitekton report --days 7` | `report --days 7` |
| `/arkitekton report-savings` | `report-savings` |
| `/arkitekton proof` | `proof` |
| `/arkitekton proof --yes` | `proof --yes` |
| `/arkitekton reprice` | `reprice` |
| `/arkitekton show` | `config show` |
| `/arkitekton set job.worker_adapt false` | `config set job.worker_adapt false` |
| `/arkitekton get KEY` | `config get KEY` |
| `/arkitekton unset KEY` | `config unset KEY` |
| `/arkitekton doctor` | `doctor` |
| `/arkitekton` (no args) | show usage |

## Step 3: Run the command

Use `arkitekton.sh` from the installed skill directory. Strip ANSI codes from output before showing it in chat (the TUI uses color codes that do not render in text).

```bash
SKILL_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/arkitekton"
bash "$SKILL_DIR/arkitekton.sh" $ARGUMENTS 2>&1 \
  | sed 's/\x1B\[[0-9;]*[mGKHF]//g'
```

Replace `$ARGUMENTS` with the parsed subcommand and arguments from Step 2.

For `run`, the job description must be passed as a single quoted string:

```bash
bash "$SKILL_DIR/arkitekton.sh" run "Build a REST API for user authentication"
```

## Step 4: Interpret and display output

**`run`**: The final lines include a summary:
```
[arkitekton] Job done: N complete, N error, N skipped
  Output: ~/.claude/arkitekton/jobs/<timestamp>/
```
Show the summary and the output directory path. If there were errors, suggest checking the per-task `.txt` files in the output directory.

**`about`**: Show the output as is. It is the check that a new version is live: version with commit hash, where the install came from, the code path, whether `claude` on PATH is the wrapper, whether the hooks are registered, the skill, the model rule and the baseline.

**`status`**: Show the output directly. It lists enabled/disabled state, mode, session model, and config file paths.

**`show`, `set`, `get`, `unset`**: Show the output directly. A change is written to the global config (with a backup) and applies from the next session. The running session keeps the model it started on.

**`proof`**: Without `--yes` it prints the plan and a cost estimate. Show it and let the user decide. With `--yes` it makes real Claude calls and spends money (the user already agreed by typing `--yes`). Run it with a Bash timeout of 600000 ms, then show the report as is. Pass `--tasks-file`, `--lean`, `--baseline`, `--cheap` and `--limit` through unchanged.

**`reprice`**: Show the output. It recomputes old session costs from transcripts and backs up the database first.

**`doctor`**: Show the check list. Say which lines FAIL and the fix printed under each.

**`report`**: Show the output table. Each row is a project with model mix and estimated cost.

**`report-savings`**: Show the output as is. It covers the running session only: the model it started on and why, the baseline and where it came from, each model or effort change with its call number, and spent against baseline cost per run.

## Step 5: No arguments -- show usage

If `$ARGUMENTS` is empty or `help`, show:

```
/arkitekton run "goal"       — decompose goal into tasks, run in parallel
/arkitekton about            — what is installed and live (version, source, hooks, wrapper)
/arkitekton status           — show config and active session model
/arkitekton report           — spend report (all time)
/arkitekton report --days 7  — spend report (last 7 days)
/arkitekton report-savings   — this session: cost vs baseline, with every model/effort change
/arkitekton show             — every setting; * marks the ones you changed
/arkitekton set KEY VALUE    — change a setting (next session), e.g. savings.baseline_model opus
/arkitekton unset KEY        — go back to the default for a setting
/arkitekton proof            — plan and cost estimate for the proof of performance
/arkitekton proof --yes      — run it: same tasks on baseline and haiku, real charges, answers checked
/arkitekton reprice          — recompute old session costs from transcripts
/arkitekton doctor           — check that arkitekton works

Docs: docs/customizing.md (config), docs/running.md (commands)
```

## Notes

- Workers run with `ARKITEKTON_DISABLE=1` so they do not recursively invoke arkitekton.
- Output for each task is saved to `~/.claude/arkitekton/jobs/<timestamp>/<task_id>.txt`.
- Thinking effort and timeout columns are visible in the TUI during live runs. When called through this skill, output is captured and shown after completion.
- Workers only read and report unless the run has `--write`: `/arkitekton run --write --test-command "python -m pytest" "goal"`. Each task then edits files in its own git worktree, and its commits are merged only when the test command passes.
- To change orchestrator model for a single run: `/arkitekton run --orchestrator-model sonnet "goal"`
- Config files: `~/.claude/arkitekton/config.json` (global), `.claude/arkitekton.json` (project override).
