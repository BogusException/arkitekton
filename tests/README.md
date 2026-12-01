# Tests

Two kinds. Run them from the project folder.

## Unit tests (no network, under a second)

```bash
bash dev-test.sh
```

Files: `tests/test_*.py`.

## System tests (real Claude calls, cost a little)

```bash
bash scripts/system-test.sh                    # all, one after the other
bash scripts/system-test.sh master-level       # one, by name
bash scripts/system-test.sh --list
```

Files: `tests/system/NAME.sh`. Add a test by adding a file there. It must exit 0 on pass.

| Test | Time | Shows |
|------|------|-------|
| `master-level` | 60-90 s | The planner moves down for an easy job and up for a hard one. Nothing is forced. |
| `master-pinned` | 60-90 s | A pinned planner stays on its model for any job. Forced. |
| `viewer-remote` | 5 s | The data viewer builds its dashboard from another machine over ssh. Needs `--host`; skips without it. |
| `rename-migration` | 15 s | An install from the 0.8.0 release (old name) upgrades to the new name with config and history kept. No Claude calls. |
| `worker-level` | 25 s | Each task is scored before launch. A worker below what its task needs moves up. Nothing is forced. |
| `dynamic-job` | 90 s | One job: the planner picks the task count and a model for each. |
| `savings-evidence` | 45 s | The savings claim against real charges: one prompt on sonnet and on haiku, checked with Claude Code's own `total_cost_usd`. |
| `proof-of-performance` | 20 s | `arkitekton proof` end to end: real charges, answer checks, projection within 50%. |
| `savings-per-turn` | 20 s | Cost and savings update after every turn, in one row, in well under a second. |

Every test prints the USD it spent first, then the checks.

### Forcing a parameter

Use these only to test a fixed setting. The unforced tests are the ones that show arkitekton deciding.

| Option | Effect |
|--------|--------|
| `--master MODEL` | Pin the planner. It will not move. (`master-pinned` uses it; default opus.) |
| `--workers N` | At most N workers at once. |
| `--worker-model MODEL` | Default worker model. |
| `--host HOST` | An ssh name. `viewer-remote` reads that machine's data over real ssh. |

```bash
bash scripts/system-test.sh --master opus master-pinned
bash scripts/system-test.sh --workers 1 dynamic-job
```

Each option reaches a test as `ST_MASTER`, `ST_WORKERS` or `ST_WORKER_MODEL`. `master-level` ignores them on purpose.

## Rules for a new test

- Do not tell the planner or the workers which model to use, or how many tasks to make. Test what they decide.
- Print the USD spent. Time comes second.
- Finish in under 120 seconds.
- Use a temp folder, never your project, and clean it up.
