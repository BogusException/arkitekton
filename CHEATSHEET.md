# architekton cheat sheet

Run every command from the folder that holds this file (your clone of architekton).

## Update to the latest release

```bash
./gitUpdate.sh
```

It fetches the newest release, replaces this folder with it, reinstalls, and runs the self-check. Edits you made in this folder are discarded. (Each release replaces the `public` branch, so a plain `git pull` fails.)

## Check that it works

`architekton-doctor` takes under a second. It checks that the wrapper comes first on PATH, the real `claude` is found, the config loads, both hooks are registered and the journal is writable. Each failure prints the fix. The wrapper also runs it once a day and prints only problems. If a session starts without the wrapper, the first prompt shows a notice.

```bash
architekton-doctor
python3 scripts/preflight.py --post
python3 src/architekton/advisor.py status
```

## Test the whole thing (about 90 seconds)

```bash
bash scripts/system-test.sh
```

Runs one real job on a copy of the sample project and shows the live status table. The job text names no models. The planner decides how many tasks to make and which model runs each. The test then checks that it made 3 or more tasks, chose 2 or more models, started 2 or more at once, finished every task, and that the cost journal recorded 2 or more models. Costs about $1 to $2. Run `architekton-doctor` first if it fails to start.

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
python3 src/architekton/advisor.py run "Summarize each file in ~/myproject/src in two sentences"
```

How to write a good job, and what the numbers mean: `docs/saving-money.md`.

## Everyday commands

| Task | Command |
|---|---|
| Turn it off or on | `python3 src/architekton/advisor.py toggle` |
| Cost report, last 7 days | `python3 src/architekton/advisor.py report --days 7` |
| Actual vs baseline savings | `python3 src/architekton/advisor.py savings` |
| Which model for a prompt | `python3 src/architekton/advisor.py classify "your prompt"` |
| Describe what is installed | `python3 scripts/preflight.py --detect` |

## Where things live

| Item | Path |
|---|---|
| Installed code and data | `~/.claude/architekton/` |
| Settings | `~/.claude/architekton/config.json` |
| Session cost log | `~/.claude/architekton/cost-journal.jsonl` |
| Claude wrapper | `~/bin/claude` (`~/bin` must come first on `PATH`) |
| Wrapper error log | `~/.claude/architekton/wrapper-errors.log` |

## If something is wrong

See `docs/troubleshooting.md`. To remove architekton: `bash scripts/uninstall.sh`.
