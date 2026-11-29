# reports

Read-only data viewer for architekton. Nothing in `src/` imports from here, and nothing here imports from `src/`. Python 3 stdlib only.

## View data on this machine

```bash
python3 reports/ark_viewer.py --open
```

## View data from another machine

Run this on the machine where you want to look at the charts. `myserver` is the ssh host that runs architekton sessions.

```bash
python3 reports/ark_viewer.py --host myserver --open
```

The script pipes itself to `python3` on the host over ssh, collects the data there, and sends back one JSON line. Nothing is installed or written on the host. The HTML is written on the machine you run it from.

Requirements: key-based ssh to the host (`BatchMode` is on, so a password prompt fails instead of hanging), and `python3` 3.9+ on the host. Test the ssh part with `ssh -o BatchMode=yes myserver true`.

## Options

| Flag | Default | Meaning |
|---|---|---|
| `--host HOST` | none | Read data from this ssh host. |
| `--ark-dir DIR` | `~/.claude/architekton` | Data directory (on the host with `--host`). |
| `--repo DIR` | this clone (local mode only) | Repo root holding `tests/benchmarks/results`. With `--host`, benchmarks are skipped unless you pass this. |
| `-o PATH` | `~/.claude/architekton/viewer.html` | Output file, on the machine you run from. |
| `--open` | off | Open the file in the default browser. |

## Data sources

All read-only, all on the host:

- `cost-journal.jsonl`, `sessions.db`, `pricing.db` in the data directory.
- `tests/benchmarks/results/*/` in the repo, if present. Dry runs are skipped. These files are git-ignored, so a normal install has none and the benchmark section stays empty.

The page embeds the data and loads Chart.js from cdnjs, so open it with network access.
