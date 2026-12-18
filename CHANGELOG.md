# Changelog

## [0.14.0] - 2026-12-18 -- CRC32(src/arkitekton/advisor.py) `E148B8D1`

### Added
- `run --write` (config `job.write_mode`): workers change files. Each task gets its own git worktree (`.arkitekton/worktrees/<task-id>`, branch `ark/<task-id>`) and a scoped tool list: Edit, Write, the test command, the lint commands and `git status/diff/add/commit`. A hook refuses an edit outside the worktree. The planner declares the files of each task, and `run` starts no worker when two tasks that can run at the same time declare the same file. Workers edit, test and fix for at most 5 rounds, then commit. The merge gate runs the test command itself and merges only branches that pass. The rest stay in their worktree and are reported. Open questions go to `QUESTIONS.md`, which is collected and never merged. New keys: `job.test_command`, `job.lint_commands`, `job.write_timeout`, `job.write_max_turns`. New flag: `--test-command`.
- `run` hands back tasks that name `.claude/hooks/` or `.claude/settings*.json`. Headless workers are refused writes there, so those tasks only failed. They are listed as "do these in your own session", saved as `handed_back` in `plan.json`, and tasks that wait for them are handed back too. If every task is handed back, `run` exits 1 and starts no worker.
- `run`: the planner can ask up to five questions before it splits the job. At a terminal they are asked once, before any worker starts; without one they are printed and `run` exits with code 2. `--no-questions` turns this off.
- Tasks can carry a `cwd`. The planner sets it when a task works in another folder (a git repo, say), and the worker starts there, so commands run without `cd` or `git -C`, which headless permission rules refuse.
- `job.worker_allowed_tools`: read-only Bash commands (git status/log/diff/show/rev-parse, ls, grep, wc) passed to workers with `--allowedTools`. Lean workers skip user allow rules, so in a folder without project rules every Bash command was refused.
- `run --add-dir DIR` (repeatable), and the planner can name folders itself. Workers get `--add-dir` for each, so a worker is not stopped by a permission prompt for a folder outside the current one.

### Changed
- Savings are measured against the model Claude Code would have started, read by the wrapper at launch: the project's `.claude/settings.json` model, else your saved `/model` default, else `savings.baseline_model`, else Sonnet. Before, `savings.baseline_model` was one fixed baseline, so a Sonnet session counted as a saving even when Sonnet was your own default. `savings.baseline_model` is now only the fallback for when no default is saved. Run `arkitekton reprice` once after updating.
- Only the runs on the model arkitekton started are credited. After a `/model` switch, or when the first reply came from another model, the runs are priced at their real cost on both sides and save nothing.
- The built-in planner model (`job.orchestrator_model`) is `opus`, as the docs already said. It was `fable` in the code. Fable costs twice as much as Opus, and no job so far has shown that it plans better.
- Each session row records `start_source` (who chose the start model) and `baseline_source` (where the baseline came from).

### Fixed
- Subagent calls were left out of session costs. They are now counted, at their real cost on both sides.
- `reprice` removes the duplicate rows written before 0.6.0 (one row per turn, each a running total) and keeps the last row of each session. Before, totals dropped those sessions entirely and kept their early snapshots.
- `reprice` rebuilds the baseline of old sessions from the `/model` history in the transcripts. A session older than the first saved `/model` gets no saving claimed.
- The once-a-day start-up warning read as a contradiction (`WARN: PATH has no repeated entries: repeated: ...`). It now says which check failed: `WARN: check failed: PATH has no repeated entries (repeated: ...)`.
- The installer added a second wrapper PATH line on each run when the profile spelled the path as `$HOME/bin` (it only matched the absolute path). Any spelling now counts, and existing duplicates are removed.
- `arkitekton-doctor --fix` removes duplicate wrapper PATH lines from `~/.bashrc`, `~/.zshrc` and `~/.profile`. It keeps the last line and backs up each file first (`backups/`). Lines that prepend several directories are never touched.
- The doctor warns on repeated live PATH entries and on duplicate profile lines. The wrapper-order failure now says what to run.
- The planner failed with "Expecting value: line 1 column 2" when a CLAUDE.md response format made it print a header such as `[Confidence: 90%]` before the JSON. The parser now skips brackets in prose, and the planner gets a headless contract through `--append-system-prompt`.
- A worker stopped by a permission prompt still exited 0 and was counted as complete. Workers now end with `BLOCKED: <reason>` when they cannot finish, and that, or an empty reply, counts as an error.

### Changed
- `/arkitekton` is model-invocable by default (`disable-model-invocation: false` in SKILL.md). Answer n at the installer prompt to make it slash-only again; the installer sets the flag back to true.
- Workers and the planner get a headless contract (no questions, no per-response formats) and a first-line marker, `ARKITEKTON-WORKER` or `ARKITEKTON-PLANNER`.
- The installer now makes the `/arkitekton` skill model-invocable by default (answer `n` to keep it slash-only).
- The `/arkitekton` skill description now says when the model should start `run` by itself (a goal with 3 or more independent parts, many files, or parallel research) and when not to (one-file edits, quick lookups, work that needs the user mid-task).
- `tests/proof-tasks/code-questions.json`: six questions about this codebase for `proof --tasks-file`, answered by reading files. Measured: Haiku answered 6 of 6 correctly for 94% less than Sonnet (`docs/proof-of-performance.md`, section 3.4).

## [0.13.1] - 2026-12-01 -- CRC32(src/arkitekton/advisor.py) `43DBFAE4`

### Fixed
- The installer's Claude Code check is a warning, not a stop. A non-login shell (ssh, cron) often has no `claude` on PATH, which made 0.13.0 refuse to install from a remote update. `arkitekton-doctor` still fails at the end if there is no Claude Code.

## [Unreleased]

### Changed
- Developer tooling, not part of the release: each run now writes an instruction file per machine (for example `tUPDATE-<MACHINE>.md`) with the exact update commands and what `/arkitekton about` must show, and `ship.sh --quick` installs from the local repository without publishing. Files named `t` plus capitals are git-ignored.

## [0.13.0] - 2026-12-01 -- CRC32(src/arkitekton/advisor.py) `43DBFAE4`

### Added
- `/arkitekton about` (`arkitekton about`): shows what is installed and live: the version with its commit hash, the branch, commit and address the install came from, the code path, whether `claude` on PATH is the wrapper, whether the hooks are registered, the skill, the model rule and the baseline. Use it to check that an update took effect.
- The installer writes `~/.claude/arkitekton/SOURCE` (branch, commit, clone address, time). `/arkitekton about` reads it.
- `scripts/update-client.sh` accepts `ARKITEKTON_URL` and `ARKITEKTON_BRANCH` to install from another repository or branch. The defaults are unchanged: GitHub, branch `public`.
- The comments in `scripts/install.sh` and `scripts/update-client.sh` now say where the clone comes from and everything the installer writes.

### Changed
- arkitekton supports Claude Code only. The installer now stops with a clear message when no `claude` is found. Nothing in the release was Codex-specific, so no feature was removed.
- Considered and recorded: a project instruction that makes Claude print a header or an archive footer on every response (a `CLAUDE.md` rule) also reaches automated runs, because `CLAUDE.md` loads in every run: `claude --print`, job workers, `proof` and tests. Claude Code tells a hook which kind of run it is (`CLAUDE_CODE_ENTRYPOINT=sdk-cli` and `CLAUDE_CODE_SESSION_ATTENDED=0` in a headless run), so such a rule can be limited to interactive sessions. arkitekton ships no such rule and needed no code change. No run in our tests added a header, so the cause of two failed proof checks is still unconfirmed. `proof` now saves the answers, and its checks search the whole reply.
- Developer tooling, not part of the release: one root command runs preflight, checks, commit, push, publish and the install on each machine.

### Fixed
- `scripts/update-client.sh` printed the version from the top of the changelog, which can differ from what was installed. It now prints the installed version and the branch it came from.
- The installer recorded the clone's local branch name as the source. After switching branches it showed the old name. It now records the branch that was actually fetched.
- `gitUpdate.sh` refuses to act as a development clone inside `~/Apps`, where an installed clone could hold the full tree.

## [0.12.2] - 2026-12-01 -- CRC32(src/arkitekton/advisor.py) `7A8E4F65`

### Fixed
- Corrected the run count in `docs/proof-of-performance.md` (four later runs of the two tasks, not eight).

## [0.12.1] - 2026-12-01 -- CRC32(src/arkitekton/advisor.py) `7A8E4F65`

### Fixed
- `docs/proof-of-performance.md` said a project `CLAUDE.md` made Sonnet fail two checks. That cause was never confirmed. The text now says so.

### Changed
- `proof` saves the first 500 characters of every answer in its result file, so a failed check can be inspected.

## [0.12.0] - 2026-12-01 -- CRC32(src/arkitekton/advisor.py) `7A8E4F65`

### Added
- `/arkitekton proof` (`advisor.py proof`): the proof of performance, runnable in your own session. It runs six small tasks on your baseline model and on a cheaper one (haiku by default), takes each cost from Claude Code's own `total_cost_usd`, checks each answer against an expected pattern, and compares arkitekton's projection with the real baseline cost. Without `--yes` it only prints the plan and a cost estimate. Options: `--baseline`, `--cheap`, `--tasks-file` (your own prompts), `--limit`, `--lean`, `--no-save`.
- `docs/proof-of-performance.md`: how to recreate each proof, what each checks, the measured results (including the ones that did not favor arkitekton), and what the proofs do not show.
- System test `proof-of-performance`.
- The `/arkitekton` skill gained `proof` and `reprice`.

## [0.11.0] - 2026-12-01 -- CRC32(src/arkitekton/advisor.py) `13F82A06`

### Fixed
- Costs and savings counted each model call several times. A transcript repeats a call's usage on every content block, so a session could show more "saved" than Claude Code charged in total (one session showed `saved $1.79` while Claude Code charged `$0.68`). Each call is now counted once, by message id. Rows recorded earlier stay wrong until you run `arkitekton reprice` (new, below).
- A session that changed model with `/model` was priced entirely at its starting model. Each call is now priced at the model that answered it.

### Added
- `arkitekton reprice` (`advisor.py reprice`): recompute every recorded session from its transcript. It copies `sessions.db` to a dated `.bak` file first. Sessions whose transcript is gone keep their recorded numbers.
- `--baseline MODEL` for `report-savings`: price a session against any model.
- The per-turn savings line ends with `(proof: /arkitekton report-savings)`.
- System test `savings-evidence`: the same prompt runs on the baseline model and on a cheaper one. Claude Code's own `total_cost_usd` is the check: arkitekton's spent figure must match the cheap run's charge, and its at-baseline figure must predict what the static run really cost.
- `/arkitekton report-savings` (and `advisor.py report-savings`): the savings of one session, read from its transcript. It shows the start model and why, the baseline and its source, each model or effort change with its call number, and the cost of each run against the baseline.

## [0.10.2] - 2026-11-29 -- CRC32(src/arkitekton/advisor.py) `F496FCBE`

### Fixed
- The installer no longer stops when `pyproject.toml` is missing (client installs from the public snapshot).

## [0.10.1] - 2026-11-29 -- CRC32(src/arkitekton/advisor.py) `F496FCBE`

### Fixed
- The installer reads the version from CHANGELOG.md when `pyproject.toml` is absent (the public snapshot has none), so the version file is written on client installs.

## [0.10.0] - 2026-11-29 -- CRC32(src/arkitekton/advisor.py) `F496FCBE`

### Added
- The displayed version now includes the 7-character abbreviated commit hash, joined with `+` (SemVer build metadata): `MAJOR.MINOR.PATCH+SHORTHASH`. `arkitekton --version` and `arkitekton-doctor` show it. The installer writes it to `~/.claude/arkitekton/VERSION`. The tag, CHANGELOG and `pyproject.toml` keep the plain version.

## [0.9.2] - 2026-11-29 -- CRC32(src/arkitekton/advisor.py) `66241080`

### Added
- System test `viewer-remote` and the runner option `--host HOST`: the data viewer builds its dashboard from another machine over real ssh. Without `--host` it skips.

### Changed
- Benchmark rerun with lean workers (parallel file summaries, both modes): 1.18x and 0.98x of plain speed, up from 0.2x and 0.4x. See `docs/saving-money.md`.

## [0.9.1] - 2026-11-29 -- CRC32(src/arkitekton/advisor.py) `66241080`

### Added
- `arkitekton` command (installed in `~/bin`): `arkitekton config show`, `arkitekton config set KEY VALUE`, `arkitekton doctor`, `arkitekton status`, `arkitekton report` and the rest of the advisor. The docs already named it; only the helper commands existed.

### Fixed
- The 0.9.0 migration left the old plugin marketplace entry in `settings.json`, which pointed at the folder it had just moved. The installer now removes it. Uninstall removes the old helper commands too.

## [0.9.0] - 2026-11-29 -- CRC32(src/arkitekton/advisor.py) `66241080`

### Changed (breaking: the rename)
- Everything called `architekton` (a misspelling) is now `arkitekton`: the Python package (`python3 -m arkitekton.advisor`), `~/.claude/arkitekton/`, the commands `arkitekton-configure` and `arkitekton-doctor`, the `/arkitekton` skill, the `arkitekton-warn` mod, the environment variables (`ARKITEKTON_MODEL`, `ARKITEKTON_SOURCE`, `ARKITEKTON_DISABLE`, `ARKITEKTON_BIN_DIR`, `ARKITEKTON_NONINTERACTIVE`) and the `[arkitekton]` message prefix.
- No manual step. `./gitUpdate.sh` (or `scripts/install.sh`) migrates an existing install: it moves `~/.claude/architekton` to `~/.claude/arkitekton` with config, journal and history intact, replaces the old hooks in `settings.json` (a backup is kept), removes the old skill, commands and mod, and recognises an old wrapper as its own. The uninstaller removes either spelling.
- Update cc-statusline too (`./update.sh` in its folder): it now reads the new names and still reads the old ones.
- System test `rename-migration` installs the 0.8.0 release into a throwaway home and upgrades it with this checkout.

## [0.8.0] - 2026-11-29 -- CRC32(src/architekton/advisor.py) `F41C9A5E`

### Added
- `./release.sh "title" [--verify HOST ...]` (private): the whole release in one command. It stamps the changelog and CRC, tests, commits, publishes, creates the GitHub release, updates this machine, and updates and system-tests each `--verify` host.
- `job.lean_context` (default on): the planner and workers start without your user-level plugins, skills and hooks (19k tokens of context instead of 170k). Only the cost-journal hook is kept, so every worker is still recorded. The 4-task sample job fell from $1.28 to $0.38 and from 89 s to 38 s. The source of the fixed context is in `docs/saving-money.md`.
- A better savings figure for jobs: `architekton costs PROJECT` and the system tests print what one plain session on the baseline model would have cost for the same work, with the fixed context counted once. New `tokens_context` column in `sessions.db`, filled from the first call of each session.
- `savings.report: session`: record every turn quietly, then show and update the statusline once, when the session ends. The installer registers the same hook for `SessionEnd`.

### Changed
- `savings.report: off` now prints nothing (it used to still print the summary line).
- The doctor, `architekton status` and the wrapper share one model choice, so the doctor shows `auto` when the project type picks the model.
- `publish.sh` pushes nothing when the files match the public branch (it used to add an identical commit each run), and names its commit after the version in `pyproject.toml`.

## [0.7.1] - 2026-11-29 -- CRC32(src/architekton/advisor.py) `9F24297D`

### Changed
- A haiku worker now moves up only when its task scores 0.60 or more (`job.worker_promote_above`). In 0.7.0 the level was 0.45, which lifted trivial planner tasks to sonnet and removed the saving. A full run now costs $1.28 against $4.33 at the opus baseline.

### Fixed
- `scripts/system-test.sh` sets `PYTHONPATH` to its own clone. On a machine where the package was not already on the path, four of five tests failed with `No module named architekton`.

## [0.7.0] - 2026-11-29 -- CRC32(src/architekton/advisor.py) `7A763CD6`

### Added
- `architekton config show | get KEY | set KEY VALUE | unset KEY` changes the global config from the command line. In a session, type `/architekton set KEY VALUE`. Keys are checked, values are validated against the schema, and every change keeps a backup. A change applies from the next session.
- `/architekton doctor` runs the self-check from inside a session.
- Workers are assessed before launch (`job.worker_adapt`, default on). Each task is scored, and a haiku worker whose task scores at or above `job.worker_promote_above` (0.45 in this release) moves up to sonnet, or to opus at `thresholds.heavy`. A model is never lowered. The promotions print as `worker 2: haiku -> sonnet [UP, task score 0.38]` and are saved in `plan.json` (`worker_notes`, `worker_scores`). `--worker-model` turns it off for that run.
- `savings.baseline_model`: the model you would use without arkitekton. Savings are measured against it. It does not change the model any session starts on.
- System test `worker-level`.

### Changed
- The installer no longer writes `default_model: sonnet`. That pin switched automatic model choice off on every installed machine. Installing 0.7.0 clears the old pin (a different value you set yourself stays).
- The model in `~/.claude/settings.json` no longer blocks automatic choice. It is used only when the project type gives no signal. A global or project `default_model` still pins. The statusline shows `auto` when the project type chose.
- The doctor command is now `arkitekton-doctor` (was the misspelled `architekton-doctor`). Install and uninstall remove the old name.

## [0.6.0] - 2026-11-29 -- CRC32(src/architekton/advisor.py) `F93945EC`

### Fixed

- Dollar totals were inflated for interactive sessions. The Stop hook runs after every turn and wrote a new row each time with the whole transcript's totals, so a session was counted once per turn (one database showed $541 where the real total was about $11). Rows now carry the session id and each turn replaces the session's row (also in the JSONL journal, where readers keep the last row per id). Older rows have no id: those with 8 turns or more are left out of totals and the report says how many; shorter ones are single-shot job sessions and stay. `advisor.py savings`, the data viewer and the savings text follow the same rule.

### Added

- Per-turn state file `~/.claude/architekton/state/session-<id>.json` (cost, baseline cost, saved USD, update time), read by the statusline. Config `savings.report`: `turn` (default) or `off`.
- `advisor.py costs PROJECT`: USD spent and saved by the sessions of one project folder.
- System tests print the USD they spent first. New tests: `master-pinned` (a pinned planner does not move), `savings-per-turn` (a real two-turn session: one row, cost grows, update under 1 s; measured 0.01 s). `scripts/system-test.sh` takes `--master`, `--workers` and `--worker-model` to force a setting, and `--help`.
- `tests/README.md`: short usage for the unit and system tests.
- Docs: `docs/saving-money.md` explains which model a session starts on and when savings update.

### Changed

- The source label in the statusline is short: `ark:sonnet(global)`, with `project`, `project config`, `settings` and `default` for the other sources. It was `global architekton config`.
- The viewer counts each session once and leaves out older per-turn snapshot rows.

### Fixed

- `tests/system/master-level.sh`: the hard job asked for an open-ended plan, and planning it sometimes ran past the 100 s limit. It now asks for at most five tasks (68 to 78 s in two runs) and the limit is 110 s.

## [0.5.0] - 2026-11-29 -- CRC32(src/architekton/advisor.py) `8A98E341`

### Added

- The planner (master) adapts to the job. It starts at `job.orchestrator_model`, scores the job text with the heuristic classifier (no extra LLM call), and moves up or down to the model that fits: a trivial job plans on Haiku, a hard one on Opus. The move is printed (`planner: sonnet (start) -> haiku [DOWN, job score 0.11, tier haiku]`) and recorded in `plan.json`. `--orchestrator-model` still pins the planner. New config key `job.orchestrator_adapt` (default `true`).
- `advisor.py run --plan-only`: plan the job, print the task table, write `plan.json`, run no workers.
- System test suite: `scripts/system-test.sh` runs every `tests/system/*.sh` in turn, or the ones named, with a summary. New test `master-level` (about 60 to 90 s) plans a trivial and a hard job at once and checks that the planner moved down for one and up for the other. The earlier test is now `tests/system/dynamic-job.sh`.
- `tests/test_planner_adapt.py`: unit tests for the planner move.

### Fixed

- Dev tooling: the maintainer update script only staged changes to files git already tracked, so a new file was left out of the commit and the publish then failed. It now stages new files too (except local-only folders).

### Changed

- Docs: `CHEATSHEET.md`, `README.md`, `docs/install.md`, `docs/contributing.md`, `docs/saving-money.md` and `docs/customizing.md` describe the adaptive planner, `--plan-only` and the system test suite.

## [0.4.0] - 2026-11-29 -- CRC32(src/architekton/advisor.py) `C5C4E070`

### Added

- `scripts/system-test.sh`: live end-to-end test. Runs a job that names no models, then checks the planner's own decisions (3 or more tasks, 2 or more models, 2 or more tasks starting at once, every task finished, 2 or more models in the cost journal). About 90 seconds.
- `plan.json` in each job folder: the planner's task list with the model, thinking level and dependencies it chose.
- `scripts/update-client.sh`: updates a user clone to the latest release, clones it first if missing, installs it and runs the self-check. `gitUpdate.sh` calls it.

### Changed

- `gitUpdate.sh` is now a dispatcher. In a user clone it runs `scripts/update-client.sh`. In the dev clone (the one with `scripts/update-dev.sh`) it also tests, commits, pushes to the local repo and publishes to GitHub first, then updates a user clone at `~/Apps/arkitekton`.
- The public repository is now `BogusException/arkitekton` (the old name misspelled the project). The previous repository was deleted. `scripts/update-client.sh` repoints an existing clone at the new URL. A clone from before the rename that lacks the script needs `git remote set-url origin https://github.com/BogusException/arkitekton.git` once.
- Docs: `README.md`, `docs/install.md`, `docs/how-it-works.md`, `docs/contributing.md`, `docs/troubleshooting.md` and `CHEATSHEET.md` now describe `gitUpdate.sh`, `arkitekton-doctor`, `scripts/system-test.sh` and the PATH-order check. The old `git pull` update instruction is gone.
- Public commits are authored as the repo owner's GitHub no-reply address. `publish.sh` refuses a commit that carries any other identity and checks that the remote holds what it just built.

### Fixed

- A worker killed by the timeout now says so in its job output file. The file was empty apart from warnings.

## [0.3.0] - 2026-11-28 -- CRC32(src/architekton/advisor.py) `CF8EEF42`

### Added

- `arkitekton-doctor` (`advisor.py doctor`): runtime self-check for the wrapper position on PATH, the real `claude` binary, config and model resolution, hook registration, journal write access and recent wrapper errors. Prints a fix per failure. The installer runs it at the end, and the wrapper runs it once a day and prints only problems.
- The warn hook shows a once-per-session notice when a session did not start through the wrapper (no model was selected for it).
- `gitUpdate.sh`: one command to update. In a client clone (origin on github.com) it fetches the public branch, hard-resets, reinstalls and runs the self-check. In a dev clone it commits tracked changes (when given a message), rebases on origin/main, pushes to origin and reinstalls. It never pushes to GitHub.

### Fixed

- `scripts/install.sh` only checked that `~/bin` was somewhere in PATH. When another directory holding a `claude` came first (`~/.local/bin` on one machine), the wrapper was bypassed and no session used architekton. The check now requires `~/bin` to come before any other `claude`, and `--yes` adds the PATH line to the shell profile.

### Changed

- `docs/saving-money.md`: added measured job cost against a plain session (a five-file job cost $1.02 and 80 s; the same work in one plain Sonnet session cost $0.51 and 34 s) and the rule of thumb for when a job pays off.
- Data viewer: the "saved" figure is now labelled "cheaper per token vs baseline" with an explanation. It prices the same tokens at the baseline model and ignores the fixed context each extra job session adds, so it can show a saving for a job that costs more than a plain session.
- Dev tooling (not shipped in the public release): `.githooks/pre-push` refuses any ref except `public` pushed to a GitHub URL, after a `main` branch holding private files was found on the public repo and deleted. `RELEASING.md` documents the rule.

## [0.2.0] - 2026-11-28 -- CRC32(src/architekton/advisor.py) `17B681D6`

### Added

- `reports/ark_viewer.py`: read-only HTML dashboard for the cost journal, sessions, pricing and benchmark data (savings, what-if model costs, activity, benchmark comparison). `--host HOST` collects the data over ssh and renders on the local machine. Standalone; nothing in `src/` depends on it.
- `docs/saving-money.md`: why a normal session shows no saving, how to write a job that does, how to check the result, and a known limitation (worker sessions are journaled at the parent session's model).
- `CHEATSHEET.md` at the repo root: update, verify, view-data and everyday commands. Documents that each release replaces the `public` branch, so a plain `git pull` fails and a fetch followed by a hard reset is the update path.
- `scripts/preflight.py --detect` mode: describes whatever is currently installed on a machine without pass/fail judgment -- identifies wrapper type (architekton, auto-brain predecessor, unknown binary, symlink), lists all hook registrations in `settings.json`, shows all installed skills and mod status, reports Claude Code version. Use this before installing on a machine with an unknown prior state.
- `scripts/install.sh --force` / `-f`: backs up and replaces an unrecognised wrapper instead of refusing. The error message now directs to `preflight.py --detect` to identify what is there first.
- `scripts/preflight.py` -- cross-platform pre/post-install verification; checks Python version, jq, Claude Code binary, wrapper integrity, all installed modules and hook scripts, hook registration in `settings.json`, skill directory, and mod status
- `docs/windows.md` -- WSL2 requirements, known issues, and Windows-specific install guidance
- `docs/contributing.md` -- developer setup: venv, git hooks, contributor settings, test commands
- Interactive PATH auto-fix in `scripts/install.sh`: detects shell profile and offers to append `~/bin` during interactive install

### Fixed

- Job runner cost accounting: planner and worker sessions inherited the parent session's `ARCHITEKTON_MODEL`, so the Stop hook journaled a Haiku worker at Sonnet prices. Job cost was overstated and savings always read $0. The runner and orchestrator now set `ARCHITEKTON_MODEL` to the model they launch. Records written by earlier versions stay wrong; do not compare them with new ones.
- `scripts/preflight.py --detect`: non-text binaries (Bun/ELF Claude Code executable) were labeled "binary (unreadable)" instead of "upstream binary" -- wrappers are always shell scripts, so an unreadable file is by definition not ours

- `scripts/install.sh` resolved to its own subdirectory instead of the project root when invoked as `bash scripts/install.sh`; all source file copies failed on a fresh clone

## [0.1.0] - 2026-11-26

Initial public release.

### Added

- Automatic model selection (Opus/Sonnet/Haiku) at Claude Code session start via `~/bin/claude` wrapper
- Heuristic complexity classifier -- scores prompts with no LLM calls, no network required
- Project fingerprinting reads `.mkproj`, `CLAUDE.md`, and dependency files to bias model selection
- Per-project cost journal (`~/.claude/architekton/cost-journal.jsonl`) with `architekton report`
- Multi-agent job runner (`architekton run`) with parallel task execution and dependency resolution
- Interactive TUI for configuration (`architekton-configure`)
- `/architekton` skill for in-session job dispatch
- Mid-session mismatch advisory via `UserPromptSubmit` hook
- `architekton-warn` Claude Code mod for in-process model tier warnings
- `scripts/install.sh` and `scripts/uninstall.sh` with backup and clean reversal
- Benchmark suite (`tests/benchmarks/`) for cost/speed/quality comparison

### Known issues

- `UserPromptSubmit` hooks do not receive `CLAUDE_MODEL` in subprocess environments (upstream: anthropics/claude-code#111757). The warn hook reads `ARCHITEKTON_MODEL` exported by the wrapper instead.
