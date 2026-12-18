# Saving money with arkitekton

Read this first: a normal interactive session does not save money by default. Jobs are the feature that can.

## Why a normal session shows no savings

1. **The model is chosen before your first prompt.** The wrapper picks the model when the session starts. It does not read your prompt. It uses your project settings, then a project or global `default_model` in your arkitekton config. If one of those names a model, that model wins. Otherwise the model follows what the project looks like (`auto` in the statusline). From 0.7.0 the installer sets no `default_model`, so automatic choice is on.
2. **Savings are measured against the model Claude Code would have started.** The wrapper reads it at launch: the project's `.claude/settings.json` model, else your saved `/model` default in `~/.claude/settings.json`, else `savings.baseline_model`, else Sonnet. If the wrapper starts that same model, the saving is $0.00 by definition. Only the runs on the start model count: after a `/model` switch the choice is yours, and those runs are priced at their real cost on both sides. Subagent calls are counted the same way.
3. **The mid-session hook only advises.** It can suggest `/model haiku` or `/model opus` after a prompt. It cannot switch the model. It prints nothing when the model already matches the prompt.

To see a saving from sessions alone, the session must start on a cheaper model than the baseline. Start one yourself: `claude --model haiku`. The cost journal records it as Haiku against the Sonnet baseline.

## Which model does a session start on?

The wrapper picks the first of these that names a model:

| Label in the statusline | Source |
|---|---|
| `project` | `.claude/settings.json` in the project, key `model` |
| `project config` | `.claude/arkitekton.json` in the project, key `default_model` |
| `global` | `~/.claude/arkitekton/config.json`, key `default_model` |
| `settings` | `~/.claude/settings.json`, key `model` (the project type is consulted first) |
| `auto` | the project type picked the model (used when nothing above pins one) |
| `default` | built in, when the project type gives no signal |

Before 0.7.0 the installer wrote `default_model: sonnet` into the global config. That pinned every session to Sonnet (`ark:sonnet(global)`). It was not the last model you used. The 0.7.0 installer clears that old pin. To pin a model yourself, run `/arkitekton set default_model opus` (or `arkitekton config set default_model opus` in a shell). `/arkitekton unset default_model` returns to automatic. A change applies from the next session. The running session keeps its model.

The planner of a job is a separate setting (`job.orchestrator_model`). It starts there and moves to fit the job.

`savings.baseline_model` is only the fallback for when no `/model` default is saved: set it to the model Claude Code starts on your plan (`/arkitekton set savings.baseline_model opus` on Max). Before 0.14.0 it was a fixed baseline for every session, so a Sonnet session counted as a saving even when Sonnet was your own default. Run `arkitekton reprice` once after updating: it rebuilds the baseline of old sessions from the `/model` history in your transcripts, claims nothing for sessions older than the first saved `/model`, and removes duplicate rows written before 0.6.0.

## Jobs: where the saving is

`advisor.py run` splits one goal into tasks. A planner model writes the task list. It starts at `job.orchestrator_model`, then moves down for a trivial job or up for a hard one, based on a score of the job text (`job.orchestrator_adapt`). The `run` output shows the move: `planner: sonnet (start) -> haiku [DOWN, job score 0.11]`. Cheap worker models (default `haiku`) run the tasks in parallel. You pay for expensive thinking once, and for the bulk work at the cheap rate.

From your clone of arkitekton:

```bash
python3 src/arkitekton/advisor.py run "Review each Python file in ~/myproject/src and write a one-paragraph summary of each"
```

A live table shows each task: waiting, running, complete or error. Worker output goes to `~/.claude/arkitekton/jobs/<timestamp>/<task>.txt`.

Useful flags:

| Flag | Meaning |
|---|---|
| `--worker-model haiku` | Model for workers when the planner does not pick one. |
| `--orchestrator-model opus` | Model for the planner. |
| `--max-parallel 4` | Workers at the same time. |
| `--timeout 300` | Seconds before a worker is killed. |
| `--thinking low` | Thinking effort for all workers: `low`, `med`, `high`, `ext`. |

## How to write a job that saves money

A job saves money when most of the work is many independent, mechanical pieces.

Good jobs:
- "Write a docstring for every function in each file under `src/`." One task per file.
- "Summarize each document in `notes/` in two sentences."
- "Check each module for unused imports and list them."

Poor jobs:
- One small task. The planner call costs more than it saves.
- Tasks where each step needs the result of the last. They cannot run in parallel.
- Work that needs deep reasoning across the whole codebase. Workers on a cheap model do each piece alone, so they cannot see the whole.

Rules that help:
1. Name the files or folders. Workers start with no memory of your session.
2. Say what each piece of output should look like.
3. Say where results go, or ask for stdout.
4. Ask for one result per file or per item. The planner then makes one task for each.

## See the saving of the session you are in

Type `/arkitekton report-savings` in the session. It reads the session transcript and prints the model the session started on and why, the baseline and its source, every model or effort change with its call number, and the cost of each run against the baseline. Outside a session, `python3 src/arkitekton/advisor.py report-savings` shows the newest session of the current folder. `--session ID` picks another one.

This report prices each call at the model that answered it. The per-turn line printed by the Stop hook prices the whole session at the starting model, so the two differ after a `/model` change.

Measured proof, and how to recreate it with `/arkitekton proof`: `docs/proof-of-performance.md`.

## Where `saved $N` comes from

In the statusline, `cost $N` is what Claude Code itself reports for the session. `saved $N` is arkitekton's number: the Stop hook prices the session's tokens at the model that answered each call, prices the same tokens at the baseline model, and writes the difference to `~/.claude/arkitekton/state/session-<id>.json`. The statusline reads that file. `saved` is a projection against the baseline, so it can be larger than `cost`. It cannot be larger than the baseline's price for the same tokens.

Do not trust the figure. Check it: `/arkitekton report-savings` prints the calls behind it. The system test `savings-evidence` checks it against real charges: it runs one prompt on the baseline model and on a cheaper one, and compares arkitekton's numbers with the `total_cost_usd` Claude Code reports for each run. Measured on 2026-12-01: haiku run charged $0.0115 (arkitekton: $0.0115). The same tokens at the sonnet baseline: $0.2297 (arkitekton). The real static sonnet run was charged $0.2116. The projection was 9% high.

Sessions recorded before 0.11.0 counted each call several times. Run `arkitekton reprice` once to recompute them from their transcripts.

## Check what happened

```bash
python3 src/arkitekton/advisor.py report --days 1
python3 src/arkitekton/advisor.py savings
python3 reports/ark_viewer.py --open
```

## What a job really costs (measured)

We ran three small jobs on a five-file sample project, one task per file, and ran one of them again as a single plain Sonnet session.

| | Job (Opus planner + Haiku workers) | Plain Sonnet session |
|---|---|---|
| Cost | $1.02 | $0.51 |
| Wall-clock | about 80 s | about 34 s |

Each Haiku worker cost about $0.02. The Opus planner cost about $0.90. Every Claude Code session loads a fixed context before it reads your prompt (about 100,000 tokens on the machine we tested: instructions, hooks, tools). The planner pays that at Opus prices, once per job. Each worker pays it at Haiku prices. We tried `--strict-mcp-config` and `--disable-slash-commands`, and they did not reduce it.

So a job pays off only when the work is big enough that Sonnet would spend well over the planner's roughly $1. Many tasks that each need real work (reading large files, long output) clear that bar. Five tiny file checks do not.

Rules of thumb:
- Under about 10 small tasks, run a plain session.
- Use a job for dozens of tasks, or tasks that each read a lot.
- The planner already drops to a cheaper model for simple jobs. To pin it, pass `--orchestrator-model`. To turn the move off, set `job.orchestrator_adapt` to `false`.
- `run --plan-only` shows the plan and the planner model without running any workers.

## When cost and savings update

The Stop hook runs after every turn. It records the session's tokens and cost so far, replacing the session's single row, and rewrites a small state file that the statusline reads (`saved $N`). Measured: the update takes about 0.01 s on a small session and 0.06 s on an 8 MB transcript, so the default is every turn (`savings.report: turn`). Set it to `session` to see the figure once, when the session ends (the row is still written every turn, so a crash loses nothing), or `off` to record only. The system test `savings-per-turn` repeats the measurement.

Before 0.6.0 each turn added a new row, so an interactive session was counted once per turn and all dollar totals were inflated. Those older rows have no session id. Rows of 8 turns or more without an id are left out of totals (the report says how many). Short ones are single-shot job sessions and stay.

## Reading the savings number

The "saved" figure compares each session's tokens priced at the baseline model with the same tokens at the model that ran. It counts the fixed context of every worker at Sonnet prices. A plain session pays that context once. In the test above the journal reported about $1.84 saved for the five-file job, while the job actually cost $0.51 more than the plain session. Treat the figure as "cheaper per token", not as "cheaper than the alternative". To judge a job, run the same work as a plain session once and compare the two totals.

Job sessions are journaled at the model that ran them since 0.2.0. Older job records were journaled at the starting session's model, so do not compare them with newer ones.

## Settings

Defaults live in `~/.claude/arkitekton/config.json`, section `job`. A project can override them in `.claude/arkitekton.json`. See `docs/customizing.md`.

## Where a job's cost comes from

Every Claude Code session starts with a fixed context: your plugins, skills, hooks and `CLAUDE.md` files. Measured with a one-word prompt on Haiku (`claude -p "say hi"`):

| Start | Context tokens | Cost |
|---|---|---|
| Normal | 170,000 | $0.0090 |
| `--setting-sources project` (no user-level plugins, skills, hooks) | 19,000 | $0.0011 |
| `--strict-mcp-config --disable-slash-commands` | 129,000 | $0.0050 |

Most of the fixed context comes from user-level settings. A job runs one planner and several workers, so it pays that context once for each of them. Plain `claude` pays it once.

Since 0.8.0 the planner and the workers start lean (`job.lean_context: true`). They keep your project files and the cost-journal hook, so each worker is still recorded. The 4-task sample job fell from $1.28 to $0.38 and from 89 s to 38 s. Set `job.lean_context` to `false` if workers need your plugins or user-level `CLAUDE.md`.

## What "saved" means for a job

The `at baseline` column prices the same tokens at the baseline model. For a job that overstates the saving, because it counts the fixed context once for every worker. A single plain session pays it once.

`arkitekton costs PROJECT` and the system tests now print a second figure: what one plain session on the baseline model would have cost for the same work (an estimate). It removes the extra copies of the fixed context: for each session after the first, one context write and one cache read per further turn. Trust the second figure for jobs. For a single session the two figures are the same.

## Speed

Before 0.8.0 a job ran slower than one plain session (0.2x to 0.4x in the benchmark) because every worker loaded the 170k-token context. With lean workers the same two benchmark jobs (parallel file summaries) took 87 s against 103 s plain, and 110 s against 108 s. A job now costs about the same time as one plain session. It wins on money (cheaper models for easy tasks), not on speed.
