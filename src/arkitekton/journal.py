"""Per-session cost journal: append and report."""

import json
import os
import re
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path

# Rough token estimates per turn for cost calculation (input + output).
# Used only when real transcript token data is unavailable.
_TOKENS_IN_PER_TURN = 500
_TOKENS_OUT_PER_TURN = 1500

_DEFAULT_PRICING = {
    "mythos": {"input_per_1m":  8.00, "output_per_1m": 40.00},
    "fable":  {"input_per_1m":  8.00, "output_per_1m": 40.00},
    "opus":   {"input_per_1m":  4.00, "output_per_1m": 20.00},
    "sonnet": {"input_per_1m":  2.00, "output_per_1m": 10.00},
    "haiku":  {"input_per_1m":  0.10, "output_per_1m":  0.50},
}

# The Stop hook runs after every turn and records the whole transcript so far. Before 0.6.0 each
# turn added a row, so an interactive session was counted once per turn. Those rows have no
# session_id. A legacy row with this many turns or more is an interactive snapshot and is left
# out of totals. Shorter legacy rows are single-shot job sessions and are kept.
LEGACY_MIN_TURNS_UNTRUSTED = 8
COUNTED_SQL = f"(session_id IS NOT NULL OR COALESCE(turns, 0) < {LEGACY_MIN_TURNS_UNTRUSTED})"

_SESSIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    date                 TEXT NOT NULL,
    project              TEXT NOT NULL,
    model                TEXT,
    baseline_model       TEXT,
    turns                INTEGER DEFAULT 0,
    heavy_prompts        INTEGER DEFAULT 0,
    light_prompts        INTEGER DEFAULT 0,
    tokens_in            INTEGER,
    tokens_out           INTEGER,
    tokens_cache_read    INTEGER,
    tokens_cache_write_5m INTEGER,
    tokens_cache_write_1h INTEGER,
    cost_actual_usd      REAL,
    cost_baseline_usd    REAL,
    session_id           TEXT,
    tokens_context       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_sessions_date    ON sessions(date);
CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project);
"""


def _journal_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(base) / "arkitekton" / "cost-journal.jsonl"


def _sessions_db_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(base) / "arkitekton" / "sessions.db"


def _ensure_sessions_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(_SESSIONS_SCHEMA)
    # Databases written before 0.6.0 have no session_id column.
    if "session_id" not in {row[1] for row in con.execute("PRAGMA table_info(sessions)")}:
        con.execute("ALTER TABLE sessions ADD COLUMN session_id TEXT")
    # Databases written before 0.8.0 have no tokens_context column.
    if "tokens_context" not in {row[1] for row in con.execute("PRAGMA table_info(sessions)")}:
        con.execute("ALTER TABLE sessions ADD COLUMN tokens_context INTEGER")
    # Databases written before 0.14.0 do not say who chose the start model or where the baseline came from.
    columns = {row[1] for row in con.execute("PRAGMA table_info(sessions)")}
    for name in ("start_source", "baseline_source"):
        if name not in columns:
            con.execute(f"ALTER TABLE sessions ADD COLUMN {name} TEXT")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_sid ON sessions(session_id) WHERE session_id IS NOT NULL")
    con.commit()
    return con


def _tier_for_model(model):
    model = model.lower()
    if "mythos" in model:
        return "mythos"
    if "fable" in model:
        return "fable"
    if "opus" in model:
        return "opus"
    if "haiku" in model:
        return "haiku"
    return "sonnet"


def _settings_model(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("model") or ""
    except Exception:
        return ""


def _fallback_baseline():
    """(tier, origin) when nothing names a model: the model Claude Code itself starts."""
    try:
        from arkitekton import config as _config
        configured = (_config.load().get("savings") or {}).get("baseline_model") or ""
        if configured:
            return _tier_for_model(configured), "savings.baseline_model (Claude Code's own default)"
    except Exception:
        pass
    return "sonnet", "built-in default"


def _baseline_choice(project_dir=None, use_env=True):
    """(tier, origin): the model Claude Code would have started without arkitekton.

    The wrapper reads it at launch (ARKITEKTON_BASELINE), because /model can change
    ~/.claude/settings.json during the session. Else: the project's .claude/settings.json
    model, else ~/.claude/settings.json (your saved /model default), else savings.baseline_model,
    else sonnet. A fixed baseline would count your own default as an arkitekton saving.
    """
    if use_env and os.environ.get("ARKITEKTON_BASELINE"):
        return (_tier_for_model(os.environ["ARKITEKTON_BASELINE"]),
                os.environ.get("ARKITEKTON_BASELINE_SOURCE") or "read at session start")
    project_dir = Path(project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    raw = _settings_model(project_dir / ".claude" / "settings.json")
    if raw:
        return _tier_for_model(raw), "model in the project's .claude/settings.json"
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    raw = _settings_model(Path(base) / "settings.json")
    if raw:
        return _tier_for_model(raw), "your saved default (model in ~/.claude/settings.json)"
    return _fallback_baseline()


def _detect_baseline_model():
    """The model Claude Code would have started without arkitekton, as a tier name."""
    return _baseline_choice()[0]


def _read_token_usage(transcript_path: str) -> dict:
    """Sum all usage blocks from a Claude Code transcript JSONL.

    Returns a dict with keys: tokens_in, tokens_out, tokens_cache_read,
    tokens_cache_write_5m, tokens_cache_write_1h. All values are ints.
    Returns all zeros if the transcript is missing or unreadable.
    """
    result = {
        "tokens_in": 0,
        "tokens_out": 0,
        "tokens_cache_read": 0,
        "tokens_cache_write_5m": 0,
        "tokens_cache_write_1h": 0,
        "tokens_context": 0,
    }
    if not transcript_path:
        return result
    # A transcript repeats a call's usage on every content block of that call. Count a call once.
    calls = {}
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for position, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    message = entry.get("message", {})
                    usage = message.get("usage")
                    if not usage:
                        continue
                    calls[message.get("id") or entry.get("uuid") or f"line-{position}"] = usage
                except (json.JSONDecodeError, TypeError, AttributeError):
                    continue
    except OSError:
        pass
    for usage in calls.values():
        if not result["tokens_context"]:
            # The first call carries the session's fixed context (plugins, skills,
            # CLAUDE.md files). Every extra session in a job pays for it again.
            result["tokens_context"] = (usage.get("input_tokens", 0)
                                        + usage.get("cache_read_input_tokens", 0)
                                        + usage.get("cache_creation_input_tokens", 0))
        result["tokens_in"] += usage.get("input_tokens", 0)
        result["tokens_out"] += usage.get("output_tokens", 0)
        result["tokens_cache_read"] += usage.get("cache_read_input_tokens", 0)
        cc = usage.get("cache_creation", {})
        result["tokens_cache_write_5m"] += cc.get("ephemeral_5m_input_tokens", 0)
        result["tokens_cache_write_1h"] += cc.get("ephemeral_1h_input_tokens", 0)
    return result


def _cost_usd(tier: str, tokens_in: int, tokens_out: int,
              tokens_cache_read: int, tokens_cache_write_5m: int,
              tokens_cache_write_1h: int, pricing: dict) -> float:
    """Compute dollar cost from token counts.

    Cache write 5m: 1.25x input rate. Cache write 1h: 2.0x input rate.
    Cache read: 0.1x input rate. These ratios hold across current Claude tiers.
    """
    p = pricing.get(tier, _DEFAULT_PRICING.get(tier, _DEFAULT_PRICING["sonnet"]))
    input_rate  = p["input_per_1m"]  / 1_000_000
    output_rate = p["output_per_1m"] / 1_000_000
    cost = (tokens_in * input_rate
            + tokens_out * output_rate
            + tokens_cache_read * input_rate * 0.10
            + tokens_cache_write_5m * input_rate * 1.25
            + tokens_cache_write_1h * input_rate * 2.00)
    return cost


def _subagent_transcripts(transcript_path):
    """Subagent transcripts of one session: <session id>/subagents/*.jsonl beside the main transcript."""
    if not transcript_path:
        return []
    folder = Path(transcript_path).with_suffix("") / "subagents"
    return sorted(folder.rglob("*.jsonl")) if folder.is_dir() else []


def _price_transcript(transcript_path, turns, actual_tier, baseline_tier, pricing, credit_tier=None):
    """Tokens and costs of one session. Read from the transcript; estimated from turns when it has none.

    With real tokens, each call is priced at the model that answered it, so a /model switch
    mid-session is priced right. actual_tier prices only the estimate. credit_tier: see
    session_timeline. Subagent calls are added at their real cost on both sides: arkitekton
    does not choose their model.
    """
    usage = _read_token_usage(transcript_path) if transcript_path else {}
    has_real_tokens = bool(usage.get("tokens_in") or usage.get("tokens_out"))
    if has_real_tokens:
        out = {"tokens_in": usage["tokens_in"], "tokens_out": usage["tokens_out"],
               "tokens_cache_read": usage["tokens_cache_read"],
               "tokens_cache_write_5m": usage["tokens_cache_write_5m"],
               "tokens_cache_write_1h": usage["tokens_cache_write_1h"],
               "tokens_context": usage["tokens_context"]}
    else:
        out = {"tokens_in": turns * _TOKENS_IN_PER_TURN, "tokens_out": turns * _TOKENS_OUT_PER_TURN,
               "tokens_cache_read": None, "tokens_cache_write_5m": None, "tokens_cache_write_1h": None,
               "tokens_context": None}
    runs = session_timeline(transcript_path, baseline_tier, pricing, credit_tier) if has_real_tokens else []
    if runs:
        out["cost_actual"] = sum(r["actual_usd"] for r in runs)
        out["cost_baseline"] = sum(r["baseline_usd"] for r in runs)
        for sub in _subagent_transcripts(transcript_path):
            sub_usage = _read_token_usage(str(sub))
            for key in ("tokens_in", "tokens_out", "tokens_cache_read", "tokens_cache_write_5m",
                        "tokens_cache_write_1h"):
                out[key] += sub_usage[key]
            sub_cost = sum(r["actual_usd"] for r in session_timeline(str(sub), baseline_tier, pricing))
            out["cost_actual"] += sub_cost
            out["cost_baseline"] += sub_cost
    else:
        args = (out["tokens_in"], out["tokens_out"], out["tokens_cache_read"] or 0,
                out["tokens_cache_write_5m"] or 0, out["tokens_cache_write_1h"] or 0, pricing)
        out["cost_actual"] = _cost_usd(actual_tier, *args)
        out["cost_baseline"] = _cost_usd(baseline_tier, *args)
    out["has_real_tokens"] = has_real_tokens
    return out


def _collapse_legacy_rows(con):
    """Rows written before 0.6.0 have no session_id: one row per turn, each a running total.

    Keep the last row of each run (same project and model, turns not falling) and delete the
    rest. The kept row gets a "legacy-<id>" session_id, so totals count it once. Returns the
    number of rows deleted.
    """
    rows = con.execute("SELECT id, project, model, turns FROM sessions WHERE session_id IS NULL "
                       "ORDER BY project, date, id").fetchall()
    keep, drop, previous = [], [], None
    for row in rows:
        if previous and previous[1:3] == row[1:3] and (row[3] or 0) >= (previous[3] or 0):
            drop.append(previous[0])
        elif previous:
            keep.append(previous[0])
        previous = row
    if previous:
        keep.append(previous[0])
    con.executemany("DELETE FROM sessions WHERE id=?", [(i,) for i in drop])
    con.executemany("UPDATE sessions SET session_id=? WHERE id=?", [(f"legacy-{i}", i) for i in keep])
    return len(drop)


def _saved_default_history(projects):
    """Sorted (UTC ISO time, tier) of every /model that saved a default, read from all transcripts.

    "Opus in plan mode, else Sonnet" counts as sonnet: normal turns run there.
    """
    pattern = re.compile(r"<local-command-stdout>Set model to `([^`]*)` and saved as your default")
    events = []
    for path in projects.glob("*/*.jsonl"):
        last_stamp = ""
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    stamp = re.search(r'"timestamp":\s*"([^"]+)"', line)
                    last_stamp = stamp.group(1) if stamp else last_stamp
                    found = pattern.search(line)
                    if found and last_stamp:
                        name = found.group(1)
                        events.append((last_stamp, "sonnet" if "else Sonnet" in name else _tier_for_model(name)))
        except OSError:
            continue
    return sorted(events)


def _transcript_start(transcript_path):
    """(first timestamp, cwd) of a transcript, or ("", "")."""
    stamp = cwd = ""
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                stamp = stamp or entry.get("timestamp") or ""
                cwd = cwd or entry.get("cwd") or ""
                if stamp and cwd:
                    break
    except OSError:
        pass
    return stamp, cwd


def _rebuilt_baseline(transcript_path, history, start_tier):
    """(tier, origin) for an old row: the project pin, else the saved default when the session started.

    With no /model history at all, the saved default never changed, so today's settings are right.
    A session older than the first recorded /model has an unknown default: no saving is claimed.
    """
    stamp, cwd = _transcript_start(transcript_path)
    if not history:
        return _baseline_choice(project_dir=cwd or None, use_env=False)
    raw = _settings_model(Path(cwd) / ".claude" / "settings.json") if cwd else ""
    if raw:
        return _tier_for_model(raw), "model in the project's .claude/settings.json"
    before = [tier for when, tier in history if when <= stamp] if stamp else []
    if before:
        return before[-1], "your saved default at session start (rebuilt from /model history)"
    return start_tier, "unknown (older than the first saved /model); no saving claimed"


def reprice_sessions(pricing=None):
    """Recompute every session row that has a transcript on disk. Returns (fixed, no_transcript, collapsed).

    Rows written before 0.11.0 counted each call several times and priced the whole session at
    the starting model. Rows written before 0.14.0 used one fixed baseline for every session and
    credited runs after a /model switch; their baseline is rebuilt from the /model history.
    """
    from arkitekton import config as _config
    pricing = pricing or _DEFAULT_PRICING
    db_path = _sessions_db_path()
    if not db_path.exists():
        return 0, 0, 0
    projects = _config.get_claude_dir() / "projects"
    con = _ensure_sessions_db(db_path)
    collapsed = _collapse_legacy_rows(con)
    history = None
    fixed = missing = 0
    for row_id, session_id, model, baseline_model, baseline_source, turns in con.execute(
            "SELECT id, session_id, model, baseline_model, baseline_source, turns FROM sessions "
            "WHERE session_id IS NOT NULL AND session_id NOT LIKE 'legacy-%'").fetchall():
        found = sorted(projects.glob(f"*/{session_id}.jsonl"))
        if not found:
            missing += 1
            continue
        actual_tier = _tier_for_model(model or "sonnet")
        if not baseline_source:
            if history is None:
                history = _saved_default_history(projects)
            baseline_model, baseline_source = _rebuilt_baseline(str(found[0]), history, actual_tier)
        priced = _price_transcript(str(found[0]), turns, actual_tier, _tier_for_model(baseline_model or "sonnet"),
                                   pricing, credit_tier=actual_tier)
        if not priced["has_real_tokens"]:
            missing += 1
            continue
        con.execute(
            """UPDATE sessions SET tokens_in=?, tokens_out=?, tokens_cache_read=?, tokens_cache_write_5m=?,
               tokens_cache_write_1h=?, tokens_context=?, cost_actual_usd=?, cost_baseline_usd=?,
               baseline_model=?, baseline_source=? WHERE id=?""",
            (priced["tokens_in"], priced["tokens_out"], priced["tokens_cache_read"], priced["tokens_cache_write_5m"],
             priced["tokens_cache_write_1h"], priced["tokens_context"], priced["cost_actual"],
             priced["cost_baseline"], baseline_model, baseline_source, row_id))
        fixed += 1
    con.commit()
    con.close()
    return fixed, missing, collapsed


def session_end(model, turns, heavy_prompts=0, light_prompts=0,
                baseline_model=None, transcript_path=None, pricing=None, session_id=None):
    """Record one completed session to both the JSONL journal and the SQLite sessions table.

    Returns a dict with cost_actual_usd and cost_baseline_usd for the session-end summary.
    Token counts are read from the transcript when transcript_path is provided; otherwise
    they are estimated from turn counts.
    """
    if pricing is None:
        pricing = _DEFAULT_PRICING
    baseline_source = "given"
    if baseline_model is None:
        baseline_model, baseline_source = _baseline_choice()
    start_source = os.environ.get("ARKITEKTON_SOURCE") or None

    now = datetime.now(timezone.utc).isoformat()
    project = os.path.basename(os.path.abspath(os.getcwd()))
    actual_tier   = _tier_for_model(model)
    baseline_tier = _tier_for_model(baseline_model)

    priced = _price_transcript(transcript_path, turns, actual_tier, baseline_tier, pricing, credit_tier=actual_tier)
    has_real_tokens = priced["has_real_tokens"]
    tokens_in, tokens_out = priced["tokens_in"], priced["tokens_out"]
    tokens_cache_read, tokens_cache_write_5m = priced["tokens_cache_read"], priced["tokens_cache_write_5m"]
    tokens_cache_write_1h, tokens_context = priced["tokens_cache_write_1h"], priced["tokens_context"]
    cost_actual, cost_baseline = priced["cost_actual"], priced["cost_baseline"]

    # --- JSONL write (backward compat) ---
    jsonl_entry = {
        "date":           now,
        "project":        project,
        "model":          model,
        "baseline_model": baseline_model,
        "turns":          turns,
        "heavy_prompts":  heavy_prompts,
        "light_prompts":  light_prompts,
        "session_id":     session_id,
    }
    jsonl_path = _journal_path()
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(jsonl_entry) + "\n")

    # --- SQLite write ---
    try:
        db_path = _sessions_db_path()
        con = _ensure_sessions_db(db_path)
        # One row per session: every turn replaces the row with the new running totals.
        con.execute(
            """INSERT INTO sessions
               (date, project, model, baseline_model, turns, heavy_prompts, light_prompts,
                tokens_in, tokens_out, tokens_cache_read, tokens_cache_write_5m,
                tokens_cache_write_1h, cost_actual_usd, cost_baseline_usd, session_id, tokens_context,
                start_source, baseline_source)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(session_id) WHERE session_id IS NOT NULL DO UPDATE SET
                 date=excluded.date, model=excluded.model, baseline_model=excluded.baseline_model,
                 turns=excluded.turns, heavy_prompts=excluded.heavy_prompts,
                 light_prompts=excluded.light_prompts, tokens_in=excluded.tokens_in,
                 tokens_out=excluded.tokens_out, tokens_cache_read=excluded.tokens_cache_read,
                 tokens_cache_write_5m=excluded.tokens_cache_write_5m,
                 tokens_cache_write_1h=excluded.tokens_cache_write_1h,
                 cost_actual_usd=excluded.cost_actual_usd, cost_baseline_usd=excluded.cost_baseline_usd,
                 tokens_context=excluded.tokens_context,
                 start_source=excluded.start_source, baseline_source=excluded.baseline_source""",
            (now, project, model, baseline_model, turns, heavy_prompts, light_prompts,
             tokens_in, tokens_out, tokens_cache_read, tokens_cache_write_5m,
             tokens_cache_write_1h, cost_actual, cost_baseline, session_id, tokens_context,
             start_source, baseline_source),
        )
        con.commit()
        con.close()
    except Exception:
        pass  # SQLite write failure must never surface to the user

    return {
        "cost_actual_usd":   cost_actual,
        "cost_baseline_usd": cost_baseline,
        "has_real_tokens":   has_real_tokens,
        "actual_tier":       actual_tier,
        "baseline_tier":     baseline_tier,
    }


def write_session_state(session_id, summary, model, turns, seconds=0.0):
    """Write the running cost and savings of one session where the statusline can read it cheaply.

    Called after every turn. A session without an id has nothing to key the file on.
    """
    if not session_id:
        return
    state_dir = _sessions_db_path().parent / "state"
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        actual, baseline = summary["cost_actual_usd"], summary["cost_baseline_usd"]
        data = {
            "session_id": session_id, "model": model, "baseline": summary["baseline_tier"],
            "turns": turns, "actual_usd": round(actual, 4), "baseline_usd": round(baseline, 4),
            "saved_usd": round(baseline - actual, 4), "estimated": not summary["has_real_tokens"],
            "update_seconds": round(seconds, 3),
            "updated": datetime.now(timezone.utc).isoformat(),
        }
        target = state_dir / f"session-{session_id}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, target)
        cutoff = datetime.now().timestamp() - 7 * 86400
        for old in state_dir.glob("session-*.json"):
            if old.stat().st_mtime < cutoff:
                old.unlink()
    except OSError:
        pass


def session_timeline(transcript_path, baseline_tier, pricing=None, credit_tier=None):
    """Group the model calls of one transcript into runs of the same model and effort.

    Each run has its real cost (priced at the model that answered) and what the same tokens
    would cost on the baseline tier. Transcripts repeat a call's usage on every content block,
    so a call is counted once, by its message id.

    credit_tier is the model arkitekton started the session on. When given, only the runs on it
    before the first model change are priced at the baseline. From a /model switch on, and for a
    session whose first reply came from another model, the choice was the user's: those runs
    get baseline = actual, so they neither save nor cost anything. Each run has "credited".
    """
    pricing = pricing or _DEFAULT_PRICING
    calls = {}
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                    message = entry.get("message") or {}
                    usage = message.get("usage")
                    if message.get("role") != "assistant" or not usage or not message.get("model"):
                        continue
                    key = message.get("id") or entry.get("uuid") or len(calls)
                    calls[key] = (entry.get("timestamp", ""), message["model"], entry.get("effort") or "", usage)
                except (json.JSONDecodeError, TypeError, AttributeError):
                    continue
    except OSError:
        return []
    runs = []
    for stamp, model, effort, usage in sorted(calls.values(), key=lambda c: c[0]):
        tier = _tier_for_model(model)
        if not runs or (runs[-1]["tier"], runs[-1]["effort"]) != (tier, effort):
            runs.append({"start": stamp, "model": model, "tier": tier, "effort": effort, "first_call": 0,
                         "calls": 0, "tokens": [0, 0, 0, 0, 0], "actual_usd": 0.0, "baseline_usd": 0.0})
        run = runs[-1]
        cache = usage.get("cache_creation") or {}
        tokens = [usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                  usage.get("cache_read_input_tokens", 0),
                  cache.get("ephemeral_5m_input_tokens", 0), cache.get("ephemeral_1h_input_tokens", 0)]
        run["calls"] += 1
        run["tokens"] = [a + b for a, b in zip(run["tokens"], tokens)]
        run["actual_usd"] += _cost_usd(tier, *tokens, pricing)
        run["baseline_usd"] += _cost_usd(baseline_tier, *tokens, pricing)
    done = 0
    is_credited = True
    for run in runs:
        run["first_call"] = done + 1
        done += run["calls"]
        if credit_tier is not None:
            is_credited = is_credited and run["tier"] == _tier_for_model(credit_tier)
            if not is_credited:
                run["baseline_usd"] = run["actual_usd"]
        run["credited"] = credit_tier is None or is_credited
    return runs


def format_session_timeline(runs, session_id, baseline_tier, baseline_origin, start_model=None, start_source=None):
    """Plain-text report: the model decisions, then the cost of each run against the baseline."""
    if not runs:
        return f"No priced model calls found for session {session_id}."
    lines = [f"Savings for session {session_id}", ""]
    if start_model:
        lines.append(f"Started on:  {start_model} (chosen by: {start_source or 'unknown'})")
    lines.append(f"Baseline:    {baseline_tier} (from: {baseline_origin}): the model Claude Code would have started.")
    lines += ["", "What changed, and when (UTC)"]
    previous = None
    for run in runs:
        when = run["start"][11:19] or "?"
        if previous is None:
            lines.append(f"  {when}  call {run['first_call']:<4} start    {run['tier']}, effort {run['effort'] or 'unknown'}")
        else:
            if run["tier"] != previous["tier"]:
                lines.append(f"  {when}  call {run['first_call']:<4} model    {previous['tier']} -> {run['tier']}")
            if run["effort"] != previous["effort"]:
                lines.append(f"  {when}  call {run['first_call']:<4} effort   {previous['effort'] or 'unknown'} -> {run['effort'] or 'unknown'}")
        previous = run
    if len(runs) == 1:
        lines.append("  no model or effort change after the start")
    col = f"{'model':<8}{'effort':<9}{'calls':>6}{'spent':>11}{'at ' + baseline_tier:>13}{'saved':>11}"
    lines += ["", col, "-" * len(col)]
    for run in runs:
        saved = run["baseline_usd"] - run["actual_usd"]
        lines.append(f"{run['tier']:<8}{run['effort'] or '-':<9}{run['calls']:>6}{'$%.4f' % run['actual_usd']:>11}"
                     f"{'$%.4f' % run['baseline_usd']:>13}{'$%.4f' % saved:>11}")
    spent = sum(r["actual_usd"] for r in runs)
    base = sum(r["baseline_usd"] for r in runs)
    pct = (base - spent) / base * 100 if base > 0 else 0.0
    lines += ["-" * len(col),
              f"{'TOTAL':<17}{sum(r['calls'] for r in runs):>6}{'$%.4f' % spent:>11}{'$%.4f' % base:>13}{'$%.4f' % (base - spent):>11}",
              f"saved {pct:.1f}% against the {baseline_tier} baseline", ""]
    if all(r["tier"] == baseline_tier for r in runs):
        lines.append(f"Every call ran on {baseline_tier}, the model Claude Code would have started anyway, "
                     "so the saving is $0.00 by definition.")
    if any(not r.get("credited", True) for r in runs):
        lines.append("Runs after a /model change are your choice, not arkitekton's: they are priced at "
                     "their real cost on both sides and save nothing.")
    lines.append("Method: the same tokens priced at the baseline model. A cheaper model may need more turns, "
                 "and that cost is not modelled. Effort changes how many tokens a call uses, not the price per token.")
    return "\n".join(lines)


def _count_turns(transcript_path):
    """Count user-role messages in a Claude Code transcript JSONL."""
    count = 0
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    if entry.get("message", {}).get("role") == "user":
                        count += 1
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return count


def _read_entries(days=None):
    path = _journal_path()
    if not path.exists():
        return []
    cutoff = None
    if days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    entries = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if cutoff is not None:
                    entry_date = datetime.fromisoformat(entry["date"])
                    if entry_date.tzinfo is None:
                        entry_date = entry_date.replace(tzinfo=timezone.utc)
                    if entry_date < cutoff:
                        continue
                entries.append(entry)
            except (json.JSONDecodeError, KeyError, ValueError):
                continue
    return entries


def query_savings(days=None, include_legacy=False) -> dict:
    """Query the SQLite sessions table for savings totals.

    Returns a dict with: sessions, actual_usd, baseline_usd, saved_usd, saved_pct, period.
    Falls back to the JSONL savings_report() data when the DB is empty or missing.
    """
    db_path = _sessions_db_path()
    period = f"last {days} days" if days is not None else "all time"
    result = {
        "sessions": 0,
        "actual_usd": 0.0,
        "baseline_usd": 0.0,
        "saved_usd": 0.0,
        "saved_pct": 0.0,
        "period": period,
        "rows": [],
    }
    if not db_path.exists():
        return result
    try:
        con = _ensure_sessions_db(db_path)  # also migrates an older database
        con.row_factory = sqlite3.Row
        clauses: list = [] if include_legacy else [COUNTED_SQL]
        params: list = []
        if days is not None:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            clauses.append("date >= ?")
            params = [cutoff]
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = con.execute(
            f"""SELECT project,
                       COUNT(*) AS sessions,
                       SUM(cost_actual_usd)   AS actual_usd,
                       SUM(cost_baseline_usd) AS baseline_usd
                FROM sessions {where}
                GROUP BY project
                ORDER BY project""",
            params,
        ).fetchall()
        result["excluded_legacy"] = 0 if include_legacy else con.execute(
            f"SELECT COUNT(*) FROM sessions WHERE NOT {COUNTED_SQL}").fetchone()[0]
        con.close()
        for row in rows:
            saved = (row["baseline_usd"] or 0.0) - (row["actual_usd"] or 0.0)
            result["rows"].append({
                "project":     row["project"],
                "sessions":    row["sessions"],
                "actual_usd":  row["actual_usd"] or 0.0,
                "baseline_usd": row["baseline_usd"] or 0.0,
                "saved_usd":   saved,
            })
        result["sessions"]    = sum(r["sessions"] for r in result["rows"])
        result["actual_usd"]  = sum(r["actual_usd"] for r in result["rows"])
        result["baseline_usd"] = sum(r["baseline_usd"] for r in result["rows"])
        result["saved_usd"]   = result["baseline_usd"] - result["actual_usd"]
        if result["baseline_usd"] > 0:
            result["saved_pct"] = result["saved_usd"] / result["baseline_usd"] * 100
    except Exception:
        pass
    return result


def project_costs(project, wait_seconds=3.0):
    """Rows for one project (a test's temp folder), oldest first, as dicts.

    The Stop hook writes a row when a session ends, which can land a moment after the process
    exits. Wait until the row count stops changing, up to wait_seconds.
    """
    import time
    db_path = _sessions_db_path()
    if not db_path.exists():
        return []
    previous, rows = -1, []
    deadline = time.monotonic() + wait_seconds
    while True:
        con = _ensure_sessions_db(db_path)
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute(
            "SELECT model, baseline_model, turns, cost_actual_usd, cost_baseline_usd, tokens_context FROM sessions "
            "WHERE project = ? ORDER BY id", (project,))]
        con.close()
        if len(rows) == previous or time.monotonic() >= deadline:
            return rows
        previous = len(rows)
        time.sleep(0.5)


def plain_equivalent(rows, pricing=None):
    """What one plain session on the baseline model would have cost for the same work.

    The baseline column prices every session's tokens at the baseline model. For a job with
    several sessions that counts the fixed context (plugins, skills, CLAUDE.md) once per session,
    though a single plain session pays for it once. This takes the extra copies out: each
    session after the first loses one context write plus a cache read per further turn.
    An estimate. Rows without a recorded context size are left as they are.
    """
    pricing = pricing or _DEFAULT_PRICING
    total = sum(r["cost_baseline_usd"] or 0 for r in rows)
    if len(rows) < 2:
        return total
    tier = _tier_for_model(rows[0]["baseline_model"] or "sonnet")
    rate = pricing.get(tier, _DEFAULT_PRICING["sonnet"])["input_per_1m"] / 1_000_000
    extra = 0.0
    for r in sorted(rows, key=lambda r: -(r.get("tokens_context") or 0))[1:]:
        context = r.get("tokens_context") or 0
        extra += context * rate * (1.25 + 0.10 * max((r["turns"] or 1) - 1, 0))
    return max(total - extra, 0.0)


def format_project_costs(project, rows):
    if not rows:
        return f"No priced sessions recorded for {project}."
    lines = [f"{'model':<8}{'turns':>6}{'spent':>10}{'at baseline':>13}", "-" * 37]
    for r in rows:
        lines.append(f"{r['model']:<8}{r['turns']:>6}{'$%.4f' % (r['cost_actual_usd'] or 0):>10}{'$%.4f' % (r['cost_baseline_usd'] or 0):>13}")
    spent = sum(r["cost_actual_usd"] or 0 for r in rows)
    base = sum(r["cost_baseline_usd"] or 0 for r in rows)
    lines += ["-" * 37, f"{'TOTAL':<8}{sum(r['turns'] for r in rows):>6}{'$%.4f' % spent:>10}{'$%.4f' % base:>13}"]
    lines.append(f"same tokens at the {rows[0]['baseline_model']} baseline: ${base:.4f}   saved ${base - spent:.4f}")
    if len(rows) > 1:
        plain = plain_equivalent(rows)
        lines.append(f"one plain {rows[0]['baseline_model']} session doing the same work (estimate): ${plain:.4f}   "
                     f"saved ${plain - spent:.4f}")
        lines.append("(the second figure counts the fixed context once, as a single session would: see docs/saving-money.md)")
    return "\n".join(lines)


def format_savings(data: dict) -> str:
    """Format query_savings() output as a human-readable savings report."""
    period   = data["period"]
    sessions = data["sessions"]
    if sessions == 0:
        return f"No session data ({period}). Run at least one ark session to begin tracking."
    rows = data["rows"]
    col  = f"{'project':<30}  {'sessions':>8}  {'actual':>10}  {'would have':>12}  {'saved':>10}  {'saved%':>7}"
    sep  = "-" * len(col)
    lines = []
    for r in rows:
        pct = (r["saved_usd"] / r["baseline_usd"] * 100) if r["baseline_usd"] > 0 else 0.0
        lines.append(
            f"{r['project']:<30}  {r['sessions']:>8}  "
            f"${r['actual_usd']:>9.4f}  ${r['baseline_usd']:>11.4f}  "
            f"${r['saved_usd']:>9.4f}  {pct:>6.1f}%"
        )
    total_row = (
        f"{'TOTAL':<30}  {sessions:>8}  "
        f"${data['actual_usd']:>9.4f}  ${data['baseline_usd']:>11.4f}  "
        f"${data['saved_usd']:>9.4f}  {data['saved_pct']:>6.1f}%"
    )
    header = (
        f"Savings report  --  {period}  ({sessions} sessions)\n"
        f"Actual routing cost vs the same tokens priced at the baseline model.\n"
    )
    out = [header, col, sep] + lines + [sep, total_row]
    if data.get("excluded_legacy"):
        out.append(f"\n{data['excluded_legacy']} older interactive-session rows are left out: before 0.6.0 each turn "
                   f"added a row, so those sessions were counted many times.")
    if data["saved_usd"] <= 0:
        out.append("\nNote: routing matched or exceeded baseline cost this period.")
    return "\n".join(out)


def report(days=None, pricing=None):
    """Return a formatted spend report string."""
    if pricing is None:
        pricing = _DEFAULT_PRICING
    entries = _read_entries(days)
    period = f"last {days} days" if days is not None else "all time"
    if not entries:
        return f"No journal entries ({period})."

    projects = {}
    for e in entries:
        proj = e.get("project", "unknown")
        if proj not in projects:
            projects[proj] = {"sessions": 0, "turns": 0, "models": {}}
        p = projects[proj]
        p["sessions"] += 1
        p["turns"] += e.get("turns", 0)
        tier = _tier_for_model(e.get("model", "sonnet"))
        p["models"][tier] = p["models"].get(tier, 0) + 1

    header = f"Cost journal  --  {period}  ({len(entries)} sessions, estimated costs)\n"
    col = f"{'project':<30}  {'sessions':>8}  {'turns':>6}  {'model mix':<20}  {'est. cost':>10}"
    sep = "-" * len(col)
    rows = []
    for proj, data in sorted(projects.items()):
        total_sessions = data["sessions"]
        total_turns = data["turns"]
        mix_parts = []
        est = 0.0
        for tier in ("mythos", "fable", "opus", "sonnet", "haiku"):
            count = data["models"].get(tier, 0)
            if count:
                pct = round(count * 100 / total_sessions)
                mix_parts.append(f"{tier[0].upper()}:{pct}%")
                tier_turns = total_turns * count / total_sessions
                p = pricing.get(tier, _DEFAULT_PRICING["sonnet"])
                est += (tier_turns * _TOKENS_IN_PER_TURN / 1_000_000) * p["input_per_1m"]
                est += (tier_turns * _TOKENS_OUT_PER_TURN / 1_000_000) * p["output_per_1m"]
        mix = " ".join(mix_parts) if mix_parts else "unknown"
        rows.append(f"{proj:<30}  {total_sessions:>8}  {total_turns:>6}  {mix:<20}  ${est:>9.2f}")

    return "\n".join([header, col, sep] + rows)


def savings_report(days=None, pricing=None):
    """Return a formatted savings report comparing actual vs baseline model cost.

    Uses the SQLite sessions table when available; falls back to JSONL estimates.
    """
    # Prefer SQLite -- it has real token counts.
    db_path = _sessions_db_path()
    if db_path.exists():
        data = query_savings(days=days)
        if data["sessions"] > 0:
            return format_savings(data)

    # JSONL fallback (pre-SQLite sessions or missing DB).
    if pricing is None:
        pricing = _DEFAULT_PRICING
    entries = _read_entries(days)
    period = f"last {days} days" if days is not None else "all time"
    if not entries:
        return f"No journal entries ({period})."

    eligible = [e for e in entries if e.get("baseline_model")]
    if not eligible:
        return (
            f"No entries with baseline_model field ({period}).\n"
            "Savings tracking requires arkitekton v0.4+ to be installed."
        )

    def _cost(tier, turns):
        p = pricing.get(tier, _DEFAULT_PRICING["sonnet"])
        return (
            (turns * _TOKENS_IN_PER_TURN / 1_000_000) * p["input_per_1m"]
            + (turns * _TOKENS_OUT_PER_TURN / 1_000_000) * p["output_per_1m"]
        )

    projects: dict = {}
    for e in eligible:
        proj = e.get("project", "unknown")
        turns = e.get("turns", 0)
        actual_tier   = _tier_for_model(e.get("model", "sonnet"))
        baseline_tier = _tier_for_model(e.get("baseline_model", "sonnet"))
        actual        = _cost(actual_tier, turns)
        counterfactual = _cost(baseline_tier, turns)
        if proj not in projects:
            projects[proj] = {"actual": 0.0, "counterfactual": 0.0, "sessions": 0}
        projects[proj]["actual"]        += actual
        projects[proj]["counterfactual"] += counterfactual
        projects[proj]["sessions"]       += 1

    total_actual = sum(d["actual"] for d in projects.values())
    total_cf     = sum(d["counterfactual"] for d in projects.values())
    total_saved  = total_cf - total_actual
    pct = (total_saved / total_cf * 100) if total_cf > 0 else 0.0

    col = f"{'project':<30}  {'sessions':>8}  {'actual':>10}  {'would have':>12}  {'saved':>10}"
    sep = "-" * len(col)
    rows = []
    for proj, data in sorted(projects.items()):
        saved = data["counterfactual"] - data["actual"]
        rows.append(
            f"{proj:<30}  {data['sessions']:>8}  "
            f"${data['actual']:>9.2f}  ${data['counterfactual']:>11.2f}  ${saved:>9.2f}"
        )
    total_row = (
        f"{'TOTAL':<30}  {len(eligible):>8}  "
        f"${total_actual:>9.2f}  ${total_cf:>11.2f}  ${total_saved:>9.2f}"
        f"  ({pct:.0f}% saved)"
    )
    header = (
        f"Savings report  --  {period}  ({len(eligible)} sessions with routing data)\n"
        f"Estimated cost of actual model routing vs always using baseline model.\n"
    )
    lines = [header, col, sep] + rows + [sep, total_row]
    if total_saved <= 0:
        lines.append("\nNote: arkitekton routed to equal or higher tiers than baseline this period.")
    return "\n".join(lines)
