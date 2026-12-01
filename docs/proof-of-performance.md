# Proof of performance

arkitekton exists to save tokens, so every saving claim needs evidence you can recreate. This page lists the proofs, how to run each one in your own setup, and the results we measured. Costs in the results are what Claude Code itself reported (`total_cost_usd`), not arkitekton's own arithmetic.

## 1. Run the proof yourself

Type these in a Claude Code session. Each runs the command and prints the output in the session.

| Command | What it shows | Cost |
|---|---|---|
| `/arkitekton report-savings` | This session: the model it started on and why, the baseline and its source, every model or effort change, and spent against baseline cost per run. | Free |
| `/arkitekton proof` | The plan and a cost estimate. Nothing runs. | Free |
| `/arkitekton proof --yes` | Six small tasks, each run on your baseline model and on haiku, with real charges, an answer check per task, and a check of arkitekton's own projection. | Up to about $3 with a 59k-token fixed context and an Opus baseline. About $0.10 with `--lean` |
| `/arkitekton proof --yes --tasks-file my.json` | The same test on your own prompts. A ready example that asks questions about this codebase: `tests/proof-tasks/code-questions.json` (start `claude` inside the clone). | Depends on your prompts |
| `/arkitekton reprice` | Recomputes old session costs from their transcripts. Run once after updating to 0.11.0. | Free |

Outside a session, replace `/arkitekton` with `arkitekton` in a shell.

Useful options for `proof`: `--baseline MODEL`, `--cheap MODEL` (default haiku), `--limit N`, `--lean`, `--no-save`. Each run saves its result to `~/.claude/arkitekton/proof/<time>.json`.

### Your own tasks

`--tasks-file` takes a JSON list. `expect` is a regular expression searched for in the answer. Leave it out and the task is cost-only: the report then tells you quality was not checked, and you compare the answers yourself.

```json
[
  {"prompt": "Summarize src/db.py in one sentence.", "expect": "connection"},
  {"prompt": "Which function in src/api.py handles login? Reply with only the name.", "expect": "\\blogin_user\\b"}
]
```

Pick tasks you would hand to a cheaper model. A task the cheaper model fails shows as FAIL, and the saving then counts only for the tasks it passes.

## 2. What each proof checks

| Proof | Where | What would make it fail |
|---|---|---|
| `proof` | `arkitekton proof --yes` | Nothing fails. It reports. The cheaper model's failures are printed as FAIL. |
| `savings-evidence` | `bash scripts/system-test.sh savings-evidence` | arkitekton's spent figure differs from Claude Code's charge by more than 10%, its at-baseline projection differs from a real static run by more than 20%, or the static run costs less than the cheap one. |
| `proof-of-performance` | `bash scripts/system-test.sh proof-of-performance` | Any run has no charge, haiku costs more than sonnet, haiku fails a check, or the projection is off by more than 50%. |
| `savings-per-turn` | `bash scripts/system-test.sh savings-per-turn` | The row count, the growth of cost, the state file or the hook time is wrong. |
| Unit tests | `bash dev-test.sh` | Double counting, per-model pricing and `reprice` regress. |

A check looks for the answer anywhere in the reply, so a header or closing line around a correct answer does not fail it. Each saved result keeps the first 500 characters of every answer (`base_answer`, `cheap_answer`), so you can read what a failed check saw.

## 3. Results

All results are from the 0.11.x to 0.12.0 code on one development machine, 2026-12-01. Your numbers will differ with your plugins, your `CLAUDE.md` files and your baseline.

### 3.1 `proof`, Opus baseline, full context

Haiku against the configured baseline (Opus), your normal setup (about 59,000 tokens of fixed context per session), six tasks.

| | Opus | Haiku |
|---|---|---|
| Total charged | $2.7685 | $0.0707 |
| Checks passed | 6 of 6 | 6 of 6 |
| Cost per correct answer | $0.4614 | $0.0118 |

Saved $2.70 (97%). arkitekton's projection of the Opus cost, made from the haiku sessions, was $2.8261: 2% above the real Opus runs.

### 3.2 `savings-evidence`, Sonnet baseline, one prompt

| | USD |
|---|---|
| Static Sonnet run, charged by Claude Code | 0.2116 |
| Haiku run, charged by Claude Code | 0.0115 |
| Haiku run, arkitekton "spent" | 0.0115 |
| Haiku run, arkitekton "at Sonnet" | 0.2297 |

The spent figure matched the charge. The projection was 9% above the real static run.

### 3.3 `proof-of-performance`, Sonnet baseline, lean, three tasks

| | Sonnet | Haiku |
|---|---|---|
| Total charged | $0.0568 | $0.0018 |
| Checks passed | 3 of 3 | 3 of 3 |

Saved 97%. The projection was 36% below the real Sonnet cost. In a lean session the fixed context is small, so how long each model's answer is matters more, and the "same tokens" projection drifts. In full-context runs (3.1 and 3.2) the projection stayed within 9%.

### 3.4 `proof` on real code questions, Sonnet baseline, lean, six tasks

Questions about this codebase that need the model to open and search files (`tests/proof-tasks/code-questions.json`), for example "which function prices a transcript's tokens?". Run from inside the clone so the files exist.

| | Sonnet | Haiku |
|---|---|---|
| Total charged | $0.7057 | $0.0413 |
| Checks passed | 6 of 6 | 6 of 6 |
| Cost per correct answer | $0.1176 | $0.0069 |

Saved $0.66 (94%). The projection of the Sonnet cost from the haiku sessions was $0.8259, 17% above the real Sonnet runs. We did not investigate why. The answers are saved in the result file.

### 3.5 Results that did not favor arkitekton

We keep these on purpose.

- A five-file job (Opus planner, Haiku workers) cost $1.02 and 80 s. One plain Sonnet session cost $0.51 and 34 s. The planner's own context dominated. Jobs pay off only on larger work. See `docs/saving-money.md`.
- Before 0.8.0 every worker loaded about 170,000 tokens of context, and jobs ran 0.2 to 0.4 times as fast as a plain session. Lean workers fixed most of it: the 4-task sample job fell from $1.28 to $0.38, and two benchmark jobs ran in 87 s against 103 s and 110 s against 108 s.
- Before 0.11.0 the statusline showed `saved $1.79` beside Claude Code's `cost $0.68`. The Stop hook counted every call once per content block. The fix counts each call once, and `arkitekton reprice` repaired 63 recorded sessions on the development machine.
- In one lean run (3.3, before the checks were loosened) Sonnet failed 2 of 3 checks under strict whole-reply patterns. We did not save the answers, so the cause is unconfirmed. A response-format rule in the project's `CLAUDE.md` is the suspect. Four later Sonnet runs of those two tasks returned bare answers. The checks now search the whole reply, and saved results keep the answers.

## 4. What the proofs do not show

1. The tasks are small and have one right answer. They show cost and correctness for mechanical work. They do not show that a cheaper model handles your hardest work. Use `--tasks-file` for that.
2. Effort is displayed but not priced, and arkitekton cannot change effort mid-session.
3. The first call of a session pays to write the fixed context to the cache. A proof run starts a new session per call, so the figures are close to a worst case for both models.
4. Results vary between runs. Run `proof` twice before you trust a small difference.

## 5. Add a result

After a run, copy the table from the report into section 3 with the date and your setup. Do not name private hosts or paths in this file: it is published.
