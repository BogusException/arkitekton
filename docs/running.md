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
| Run a job that uses another folder | `... run --add-dir ~/Projects/other "describe the goal"` |
| Run a job whose workers change files | `... run --write --test-command "python -m pytest" "describe the goal"` |
| Run a job without planner questions | `... run --no-questions "describe the goal"` |

Planner and workers run headless. The planner may return up to five questions before it splits the job. At a terminal arkitekton asks them one by one (Enter takes the recommendation). Without a terminal it prints them and exits with code 2: add the answers to the goal text and run again, or pass `--no-questions`. Tasks that name `.claude/hooks/` or `.claude/settings*.json` are not run: headless workers are refused writes there. `run` lists them as work for your own session, saves them under `handed_back` in `plan.json`, and holds back any task that waits for them. A worker that cannot finish ends its reply with `BLOCKED: <reason>`, and the task counts as an error, not as complete. Each worker prompt starts with the line `ARKITEKTON-WORKER` (the planner's with `ARKITEKTON-PLANNER`), so a rule in your CLAUDE.md can switch off per-response formats for them.

### Write mode

Without `--write`, workers read and report. They cannot edit files. With `--write` (or `job.write_mode`), each task changes files in its own git worktree and the result is merged only when the tests pass.

1. Before the planner starts, `run` checks the folder: it must be a git repository with no uncommitted changes to tracked files, and the test command must pass. If the tests fail at the start, no branch could pass the merge gate, so the job is refused.
2. The planner declares the files of each task. If two tasks declare the same file, `run` reports the conflict and starts no worker. Two tasks may share a file only when one waits for the other (`depends_on`).
3. Each worker starts in `.arkitekton/worktrees/<task-id>` on branch `ark/<task-id>`. It may edit files, run the test command and the lint commands, and use `git status`, `git diff`, `git add` and `git commit`. A hook refuses an edit outside its worktree. `git push`, WebFetch and WebSearch are denied, whatever the project's allow rules say.
4. The worker edits, runs the full test suite and fixes failures, for at most 5 rounds, then commits. It never asks a question. Open questions go to `QUESTIONS.md`, which `run` copies to the job output folder and never merges.
5. The merge gate runs when the worker ends. It joins the branch with the work merged so far, runs the test command itself and merges only when the exit code is 0. It also refuses a branch with uncommitted work or with changes outside the declared files.
6. `run` prints one line per task: `merged`, `no changes` or `NOT merged` with the reason. An unmerged branch and its worktree stay for you. Remove them before the next job that uses the same task id: `git worktree remove --force .arkitekton/worktrees/<task-id>; git branch -D ark/<task-id>`.

Workers also get the Bash allow rules of the project's `.claude/settings.json`. A broad rule there, such as `Bash(python3 *)`, lets a worker run code that writes outside its worktree. `run` prints those rules at the start. Remove the broad ones before you rely on write mode in that project.

The 5-round limit is an instruction to the worker. The merge gate is the check that does not depend on the worker.

The test command runs in the worktree, so it must test the code in that folder. A command that imports an installed copy of the project (a virtual environment with an editable install, for example) tests the wrong code. Use a form such as `PYTHONPATH=src python -m pytest`.

## 3. Environment modes

This project has no staging or production deployment. It runs identically on every machine after `scripts/install.sh`. Config is per-user (`~/.claude/arkitekton/config.json`) and per-project (`.claude/arkitekton.json`).

The only runtime distinction is `ARKITEKTON_DISABLE=1`, which bypasses arkitekton for a single session without changing any config.
