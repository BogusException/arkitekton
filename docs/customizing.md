# Customizing

## 1. Configuration

Config files are JSON. The global file is `~/.claude/arkitekton/config.json`; project overrides go in `.claude/arkitekton.json` at the project root. Project keys win over global keys. See `config/.defaults/global.json` and `config/.defaults/project.json` for the factory defaults (read-only reference copies).

| Key | Default | Effect |
|-----|---------|--------|
| `enabled` | `true` | Set `false` to disable arkitekton globally without uninstalling |
| `mode` | `"auto"` | `"auto"` selects model at session start; `"advisory"` only warns mid-session |
| `default_model` | unset | Pins every session to this model. Unset (the default) lets the project type choose; `sonnet` is used when it gives no signal |
| `models.haiku` | `"haiku"` | Alias or full model ID to use for the haiku tier |
| `models.sonnet` | `"sonnet"` | Alias or full model ID to use for the sonnet tier |
| `models.opus` | `"opus"` | Alias or full model ID to use for the opus tier |
| `thresholds.light` | `0.30` | Complexity score at or below this resolves to haiku |
| `thresholds.heavy` | `0.65` | Complexity score at or above this resolves to opus |
| `pricing.opus.input_per_1m` | `15.00` | $/1M input tokens for opus (used by cost report) |
| `pricing.opus.output_per_1m` | `75.00` | $/1M output tokens for opus |
| `pricing.sonnet.input_per_1m` | `3.00` | $/1M input tokens for sonnet |
| `pricing.sonnet.output_per_1m` | `15.00` | $/1M output tokens for sonnet |
| `pricing.haiku.input_per_1m` | `0.80` | $/1M input tokens for haiku |
| `pricing.haiku.output_per_1m` | `4.00` | $/1M output tokens for haiku |
| `job.orchestrator_model` | `"opus"` | Model used to plan a job (decompose into tasks) |
| `job.orchestrator_adapt` | `true` | The planner starts at `job.orchestrator_model`. The job text is scored (no LLM call) and the planner moves up or down to the model that fits it. `--orchestrator-model` on the command line turns this off for that run |
| `job.lean_context` | `true` | Planner and workers start without your user-level plugins, skills and hooks. About 19k tokens of context instead of 170k, so a job costs far less. Project `CLAUDE.md` and `.claude/` still apply. Set `false` for your full setup |
| `job.worker_adapt` | `true` | Before launch each task is scored (no LLM call). A worker whose task is harder than its assigned model moves up. Never down. `--worker-model` turns this off for that run |
| `job.worker_promote_above` | `0.60` | A task scoring at or above this moves a haiku worker up to sonnet (at or above `thresholds.heavy`: opus). Raise it to keep more work on haiku |
| `savings.baseline_model` | `""` | The model Claude Code starts when no model is saved (on a Max plan: `opus`). Savings are measured against the model Claude Code would have started: the project's `.claude/settings.json` model, else your saved `/model` default (`~/.claude/settings.json`), else this key, else `sonnet` |
| `savings.report` | `"turn"` | `turn`: after every turn, refresh the session row and the state file the statusline reads, and print one line. `session`: record every turn quietly, then update the statusline and print once when the session ends. `off`: record only |
| `job.worker_model` | `"haiku"` | Default model for each task worker |
| `job.max_parallel` | `4` | Maximum concurrent worker sessions |
| `job.worker_timeout` | `300` | Seconds before a worker is killed |
| `job.worker_max_turns` | `20` | `--max-turns` passed to each worker |
| `job.worker_allowed_tools` | read-only git, `ls`, `grep`, `wc` | `--allowedTools` for each worker. Lean workers skip your user allow rules, so without this every Bash command in a folder with no project rules waits for an approval nobody can give. `[]` passes none. |
| `job.write_mode` | `false` | Workers change files. Each task gets its own git worktree, and its commits are merged only when `job.test_command` passes. Same as `run --write`. See [running.md](running.md#write-mode) |
| `job.test_command` | `""` | Command that runs the full test suite from the repository root. Write mode needs it. Workers run it, and the merge gate runs it again |
| `job.lint_commands` | `[]` | Lint commands a write-mode worker may run |
| `job.write_timeout` | `1800` | Seconds before a write-mode worker is killed. Also the limit for one test run at the merge gate |
| `job.write_max_turns` | `60` | `--max-turns` for a write-mode worker |
| `job.orchestrator_preamble` | `""` | Text prepended to the orchestrator prompt; set to `/plan\n` to invoke the native `/plan` skill |
| `job.thinking_map` | `{"haiku":"low","sonnet":"med","opus":"high"}` | Maps model tier to the thinking effort label shown in the TUI; modify to change per-tier defaults |
| `job.worker_thinking` | `""` | Force all workers to a fixed effort label (`"low"`, `"med"`, `"high"`, `"ext"`); empty string derives from model via `thinking_map` |

### Thinking effort levels

The `[eff ]` column in the TUI and the `thinking` field in job config use these canonical labels:

| Label | Meaning | Model default |
|-------|---------|---------------|
| `low` | Routine mechanical work | haiku |
| `med` | Moderate analysis | sonnet |
| `high` | Deep reasoning required | opus |
| `ext` | Maximum effort, use sparingly | (none) |

**Aliases** -- the following are accepted in config and in orchestrator JSON output and normalized at runtime with a warning so you can find and fix them:

| Alias | Resolves to |
|-------|-------------|
| `medium`, `normal`, `moderate` | `med` |
| `minimal`, `minimum` | `low` |
| `extreme`, `max`, `maximum`, `extended`, `ultra` | `ext` |

Case is ignored (`HIGH`, `Med`, `high` all work). Unknown values pass through with a warning and are displayed as-is.

**Model values** accept either a tier alias (`haiku`, `sonnet`, `opus`) or a full model ID (`claude-opus-4-7`, `claude-haiku-4-5-20251001`). Unrecognized values emit a warning at session start and will cause workers to fail if the model is unavailable.

**One-off overrides without editing config** -- the `run` subcommand accepts CLI flags that take precedence over config for a single job:

```bash
# Use a different orchestrator for one job
PYTHONPATH=src python -m arkitekton.advisor run --orchestrator-model sonnet "my goal"

# Override worker model, parallelism, and timeout
PYTHONPATH=src python -m arkitekton.advisor run \
  --worker-model sonnet \
  --max-parallel 2 \
  --timeout 600 \
  "build a REST API"

# Force all workers to high thinking effort
PYTHONPATH=src python -m arkitekton.advisor run --thinking high "audit the codebase"
```

Run `python -m arkitekton.advisor run --help` for the full flag reference.

**Environment override:** Set `ARKITEKTON_DISABLE=1` to bypass arkitekton for one session without touching config.

## 2. Extension points

- **To add a new fingerprint rule:** edit `src/arkitekton/fingerprint.py`. Add a new block in `detect()` before the `return {"tier": None, ...}` line. Follow the existing pattern: read a file, check a condition, return early with a tier and reason string.
- **To add a new complexity signal:** edit `src/arkitekton/classifier.py`. Add a pattern to `HEAVY_PATTERNS` or `LIGHT_PATTERNS`. Each distinct match adds or subtracts `SIGNAL_WEIGHT` (0.12) from the score.
- **To add a new CLI subcommand:** add a `run_*` function and register it in `build_parser()` in `src/arkitekton/advisor.py`.

## 3. Changing default behaviour

- **Force a specific model for a project:** add `"default_model": "opus"` to `.claude/arkitekton.json` in that project root.
- **Use a pinned model ID instead of an alias:** set `"models": {"opus": "claude-opus-4-7"}` in global config to map the tier to a specific model version.
- **Raise the threshold for Opus:** increase `thresholds.heavy` above `0.65` to require higher complexity before recommending Opus.
- **Switch to advisory-only mode:** set `"mode": "advisory"` to disable automatic model selection at session start while keeping the mid-session warn hook active.
