# arkitekton cheat sheet

Run every command from the folder that holds this file (your clone of arkitekton).

## Update to the latest release

```bash
./gitUpdate.sh
```

It fetches the newest release, replaces this folder with it, reinstalls, and runs the self-check. Edits you made in this folder are discarded. (Each release replaces the `public` branch, so a plain `git pull` fails.)

After an update, run `arkitekton reprice` once. It recomputes old session costs from their transcripts (0.11.0 fixed double counting, 0.14.0 measures against the model Claude Code would have started) and backs up the database first.

## See what a session saved

Type `/arkitekton report-savings` in the session. It lists every model or effort change and the cost of each run against the baseline. In a shell: `python3 src/arkitekton/advisor.py report-savings [--session ID] [--baseline MODEL]`.

## Prove the savings

| In a session | What it does |
|---|---|
| `/arkitekton report-savings` | Cost of this session against the baseline, with every model or effort change. |
| `/arkitekton proof` | Plan and cost estimate. Free. |
| `/arkitekton proof --yes` | Real test: six tasks on your baseline and on haiku, charges from Claude Code, answers checked. Add `--lean` to cost far less. |
| `/arkitekton proof --yes --tasks-file my.json` | The same on your own prompts. |

Results and limits: `docs/proof-of-performance.md`.

## Check that it works

`arkitekton-doctor` takes under a second. It checks that the wrapper comes first on PATH, the real `claude` is found, the config loads, both hooks are registered and the journal is writable. Each failure prints the fix. The wrapper also runs it once a day and prints only problems. If a session starts without the wrapper, the first prompt shows a notice.

```bash
arkitekton-doctor
python3 scripts/preflight.py --post
python3 src/arkitekton/advisor.py status
```

## Test the whole thing

```bash
bash scripts/system-test.sh              # every test, one after the other
bash scripts/system-test.sh master-level # one test by name
bash scripts/system-test.sh --list
```

These tests make real Claude calls and print the USD each spent. Each is a file in `tests/system/`. Options and rules: `tests/README.md`. Force a setting with `--master MODEL`, `--workers N` or `--worker-model MODEL`.

| Test | Time | What it shows |
|------|------|---------------|
| `master-level` | about 60 to 90 s | The planner starts at one model, scores the job, and moves down for a trivial job and up for a hard one. Plans only, no workers. |
| `master-pinned` | about 60 to 90 s | A planner pinned with `--master` stays on its model for an easy and a hard job. |
| `savings-per-turn` | about 20 s | A real two-turn session: one row, cost and savings updated after each turn in about 0.01 s. |
| `savings-evidence` | about 45 s | Proof of the savings claim: one prompt on the baseline model and on haiku, checked against the charges Claude Code reports. Costs a few cents. |
| `proof-of-performance` | about 20 s | The `proof` command end to end, lean, three tasks: charges present, haiku cheaper, answers correct, projection close. |
| `dynamic-job` | about 90 s | One real job. The planner picks the task count and a model per task. Shows the live status table. Costs about $1 to $2. |

Run `arkitekton-doctor` first if a test fails to start.

## See your data

```bash
python3 reports/ark_viewer.py --open
```

From another machine, when the sessions run on a server you can ssh to without a password:

```bash
python3 reports/ark_viewer.py --host myserver --open
```

Replace `myserver` with the ssh host name. Details: `reports/README.md`.

## Save money with a job

A normal session starts on one model and shows no saving. A job splits work across cheap parallel workers:

```bash
python3 src/arkitekton/advisor.py run "Summarize each file in ~/myproject/src in two sentences"
```

How to write a good job, and what the numbers mean: `docs/saving-money.md`.

## Everyday commands

| Task | Command |
|---|---|
| Show / change a setting (next session) | `python3 src/arkitekton/advisor.py config show` / `config set KEY VALUE` / `config unset KEY` (in a session: `/arkitekton set KEY VALUE`) |
| Turn it off or on | `python3 src/arkitekton/advisor.py toggle` |
| Cost report, last 7 days | `python3 src/arkitekton/advisor.py report --days 7` |
| Actual vs baseline savings | `python3 src/arkitekton/advisor.py savings` |
| Which model for a prompt | `python3 src/arkitekton/advisor.py classify "your prompt"` |
| Describe what is installed | `python3 scripts/preflight.py --detect` |

## Where things live

| Item | Path |
|---|---|
| Installed code and data | `~/.claude/arkitekton/` |
| Settings | `~/.claude/arkitekton/config.json` |
| Session cost log | `~/.claude/arkitekton/cost-journal.jsonl` |
| Claude wrapper | `~/bin/claude` (`~/bin` must come first on `PATH`) |
| Wrapper error log | `~/.claude/arkitekton/wrapper-errors.log` |

## If something is wrong

See `docs/troubleshooting.md`. To remove arkitekton: `bash scripts/uninstall.sh`.
