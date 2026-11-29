"""Per-session cost journal: append and report."""

import json
import os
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
    cost_baseline_usd    REAL
);
CREATE INDEX IF NOT EXISTS idx_sessions_date    ON sessions(date);
CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project);
"""


def _journal_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(base) / "architekton" / "cost-journal.jsonl"


def _sessions_db_path():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return Path(base) / "architekton" / "sessions.db"


def _ensure_sessions_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(_SESSIONS_SCHEMA)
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


def _detect_baseline_model():
    """Read the configured model from ~/.claude/settings.json; return tier name."""
    try:
        base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        settings = Path(base) / "settings.json"
        data = json.loads(settings.read_text(encoding="utf-8"))
        raw = data.get("model", "")
        if raw:
            return _tier_for_model(raw)
    except Exception:
        pass
    return "sonnet"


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
    }
    if not transcript_path:
        return result
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    usage = entry.get("message", {}).get("usage")
                    if not usage:
                        continue
                    result["tokens_in"] += usage.get("input_tokens", 0)
                    result["tokens_out"] += usage.get("output_tokens", 0)
                    result["tokens_cache_read"] += usage.get("cache_read_input_tokens", 0)
                    cc = usage.get("cache_creation", {})
                    result["tokens_cache_write_5m"] += cc.get("ephemeral_5m_input_tokens", 0)
                    result["tokens_cache_write_1h"] += cc.get("ephemeral_1h_input_tokens", 0)
                except (json.JSONDecodeError, TypeError, AttributeError):
                    continue
    except OSError:
        pass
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


def session_end(model, turns, heavy_prompts=0, light_prompts=0,
                baseline_model=None, transcript_path=None, pricing=None):
    """Record one completed session to both the JSONL journal and the SQLite sessions table.

    Returns a dict with cost_actual_usd and cost_baseline_usd for the session-end summary.
    Token counts are read from the transcript when transcript_path is provided; otherwise
    they are estimated from turn counts.
    """
    if pricing is None:
        pricing = _DEFAULT_PRICING
    if baseline_model is None:
        baseline_model = _detect_baseline_model()

    now = datetime.now(timezone.utc).isoformat()
    project = os.path.basename(os.path.abspath(os.getcwd()))
    actual_tier   = _tier_for_model(model)
    baseline_tier = _tier_for_model(baseline_model)

    # Read real token data from transcript; fall back to per-turn estimates.
    usage = _read_token_usage(transcript_path) if transcript_path else {}
    has_real_tokens = bool(usage.get("tokens_in") or usage.get("tokens_out"))

    if has_real_tokens:
        tokens_in            = usage["tokens_in"]
        tokens_out           = usage["tokens_out"]
        tokens_cache_read    = usage["tokens_cache_read"]
        tokens_cache_write_5m = usage["tokens_cache_write_5m"]
        tokens_cache_write_1h = usage["tokens_cache_write_1h"]
    else:
        tokens_in            = turns * _TOKENS_IN_PER_TURN
        tokens_out           = turns * _TOKENS_OUT_PER_TURN
        tokens_cache_read    = None
        tokens_cache_write_5m = None
        tokens_cache_write_1h = None

    cost_actual = _cost_usd(actual_tier, tokens_in, tokens_out,
                             tokens_cache_read or 0, tokens_cache_write_5m or 0,
                             tokens_cache_write_1h or 0, pricing)
    cost_baseline = _cost_usd(baseline_tier, tokens_in, tokens_out,
                               tokens_cache_read or 0, tokens_cache_write_5m or 0,
                               tokens_cache_write_1h or 0, pricing)

    # --- JSONL write (backward compat) ---
    jsonl_entry = {
        "date":           now,
        "project":        project,
        "model":          model,
        "baseline_model": baseline_model,
        "turns":          turns,
        "heavy_prompts":  heavy_prompts,
        "light_prompts":  light_prompts,
    }
    jsonl_path = _journal_path()
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(jsonl_entry) + "\n")

    # --- SQLite write ---
    try:
        db_path = _sessions_db_path()
        con = _ensure_sessions_db(db_path)
        con.execute(
            """INSERT INTO sessions
               (date, project, model, baseline_model, turns, heavy_prompts, light_prompts,
                tokens_in, tokens_out, tokens_cache_read, tokens_cache_write_5m,
                tokens_cache_write_1h, cost_actual_usd, cost_baseline_usd)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (now, project, model, baseline_model, turns, heavy_prompts, light_prompts,
             tokens_in, tokens_out, tokens_cache_read, tokens_cache_write_5m,
             tokens_cache_write_1h, cost_actual, cost_baseline),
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


def query_savings(days=None) -> dict:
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
        con = sqlite3.connect(db_path)
        con.row_factory = sqlite3.Row
        where = ""
        params: list = []
        if days is not None:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            where = "WHERE date >= ?"
            params = [cutoff]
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
        f"Actual routing cost vs always using baseline model (usually Fable).\n"
    )
    out = [header, col, sep] + lines + [sep, total_row]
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
            "Savings tracking requires architekton v0.4+ to be installed."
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
        lines.append("\nNote: architekton routed to equal or higher tiers than baseline this period.")
    return "\n".join(lines)
