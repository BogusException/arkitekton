# Running

## 1. Quick start

After install, `claude` just works. The wrapper is transparent -- every session start automatically picks the right model based on the project and prints a one-line advisory:

```
[arkitekton] Starting with sonnet (auto)
```

## 2. Common tasks

| Task | Command |
|------|---------|
| Run tests | `bash dev-test.sh` |
| Run tests with output | `PYTHONPATH=src python -m unittest discover -s tests -v` |
| Check current config | `PYTHONPATH=src python -m arkitekton.advisor status` |
| Score a prompt | `echo "your prompt" \| PYTHONPATH=src python -m arkitekton.advisor classify` |
| Disable arkitekton | `PYTHONPATH=src python -m arkitekton.advisor toggle off` |
| Re-enable | `PYTHONPATH=src python -m arkitekton.advisor toggle on` |
| Bypass for one session | `ARKITEKTON_DISABLE=1 claude` |
| Spend report (last 7 days) | `PYTHONPATH=src python -m arkitekton.advisor report --days 7` |
| Spend report (all time) | `PYTHONPATH=src python -m arkitekton.advisor report` |
| Savings of this session (in a session: `/arkitekton report-savings`) | `PYTHONPATH=src python -m arkitekton.advisor report-savings` |
| Proof of performance, plan only (in a session: `/arkitekton proof`) | `PYTHONPATH=src python -m arkitekton.advisor proof` |
| Proof of performance, run it (in a session: `/arkitekton proof --yes`) | `PYTHONPATH=src python -m arkitekton.advisor proof --yes` |
| Recompute old session costs | `PYTHONPATH=src python -m arkitekton.advisor reprice` |
| Run a multi-agent job | `PYTHONPATH=src python -m arkitekton.advisor run "describe the goal"` |

## 3. Environment modes

This project has no staging or production deployment. It runs identically on every machine after `scripts/install.sh`. Config is per-user (`~/.claude/arkitekton/config.json`) and per-project (`.claude/arkitekton.json`).

The only runtime distinction is `ARKITEKTON_DISABLE=1`, which bypasses arkitekton for a single session without changing any config.
