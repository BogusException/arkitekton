#!/usr/bin/env python3
"""Build a self-contained HTML dashboard from architekton data.

Reads (read-only):
  ~/.claude/architekton/cost-journal.jsonl   per-session turn log
  ~/.claude/architekton/sessions.db          token counts and cost per session
  ~/.claude/architekton/pricing.db           price snapshots
  tests/benchmarks/results/*/                benchmark runs (manifest.json, result.json)

Writes one HTML file with the data embedded. Charts load Chart.js from cdnjs.

Local:   python3 reports/ark_viewer.py --open
Remote:  python3 reports/ark_viewer.py --host myserver --open
         Runs the collector on HOST over ssh (this script is piped to the remote
         python3, nothing is installed there) and renders the page locally.
"""
import argparse
import json
import sqlite3
import subprocess
import sys
import webbrowser
from pathlib import Path

# __file__ is undefined when the script is piped to a remote python3 over ssh.
HERE = Path(globals().get("__file__", ".")).resolve().parent
DEFAULT_ARK_DIR = "~/.claude/architekton"
DEFAULT_REPO = str(HERE.parent)  # local mode only; under ssh __file__ is undefined
CURRENT_TIERS = ("haiku", "sonnet", "opus", "fable")


def read_journal(ark_dir):
    path = ark_dir / "cost-journal.jsonl"
    rows = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def read_db(ark_dir, name, sql):
    path = ark_dir / name
    if not path.exists():
        return []
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql)]
    finally:
        con.close()


def read_prices(ark_dir):
    # Newest snapshot only. Price for a tier is the newest model of that tier,
    # which is the first row listed per tier in the pricing page order.
    snaps = read_db(ark_dir, "pricing.db", "SELECT id, fetched_at FROM pricing_snapshots ORDER BY id DESC LIMIT 1")
    if not snaps:
        return {"fetched_at": None, "tiers": {}, "all": []}
    sid = snaps[0]["id"]
    rows = read_db(
        ark_dir, "pricing.db",
        f"SELECT model_name, tier, input_per_1m, output_per_1m, cache_write_5m, cache_write_1h, cache_read "
        f"FROM model_prices WHERE snapshot_id={sid} ORDER BY id",
    )
    tiers = {}
    for r in rows:
        if r["tier"] in CURRENT_TIERS and r["tier"] not in tiers:
            tiers[r["tier"]] = r
    return {"fetched_at": snaps[0]["fetched_at"], "tiers": tiers, "all": rows}


def read_benchmarks(results):
    runs = []
    for mf in sorted(results.glob("*/manifest.json")):
        try:
            man = json.loads(mf.read_text())
        except json.JSONDecodeError:
            continue
        if man.get("dry_run"):
            continue
        tests = []
        for t in man.get("tests", []):
            rf = mf.parent / t.get("dir", "") / "result.json"
            if not rf.is_file():
                tests.append({"id": t["id"], "category": t.get("category"), "status": t.get("status")})
                continue
            r = json.loads(rf.read_text())
            tests.append({
                "id": r.get("id", t["id"]),
                "name": r.get("name"),
                "category": r.get("category", t.get("category")),
                "status": r.get("status", t.get("status")),
                "expected": r.get("expected"),
                "selected": r.get("selected_model"),
                "ark_s": (r.get("architekton") or {}).get("elapsed_s"),
                "plain_s": (r.get("plain") or {}).get("elapsed_s"),
                "ark_tokens": (r.get("architekton") or {}).get("ark_total_tokens"),
                "plain_tokens": (r.get("plain") or {}).get("plain_tokens"),
                "overhead_tokens": r.get("overhead_tokens"),
                "speedup": r.get("speedup"),
                "cost_note": r.get("cost_note"),
            })
        runs.append({"run_id": man["run_id"], "mode": man.get("mode"), "tests": tests})
    return runs


# The Stop hook runs after every turn. Before 0.6.0 each turn added a row with no session id, so an
# interactive session was counted once per turn. Rows with this many turns or more and no id are
# such snapshots and are left out of totals (same rule as journal.COUNTED_SQL).
LEGACY_MIN_TURNS = 8


def is_counted(row):
    return bool(row.get("session_id")) or (row.get("turns") or 0) < LEGACY_MIN_TURNS


def count_once(rows):
    """Keep the last row per session id, plus legacy rows that were single-shot sessions."""
    last = {}
    out = []
    for row in rows:
        sid = row.get("session_id")
        if sid:
            last[sid] = row
        elif is_counted(row):
            out.append(row)
    return out + list(last.values())


def build_data(ark_dir, repo):
    ark_dir = Path(ark_dir).expanduser()
    # Benchmark results are git-ignored and absent from public installs, so they are optional.
    results = Path(repo).expanduser() / "tests" / "benchmarks" / "results" if repo else Path("/nonexistent")
    journal_rows = read_journal(ark_dir)
    session_rows = read_db(ark_dir, "sessions.db", "SELECT * FROM sessions ORDER BY date")
    journal_rows = count_once(journal_rows)
    for row in session_rows:
        row["counted"] = is_counted(row)
    return {
        "journal": journal_rows,
        "sessions": session_rows,
        "pricing": read_prices(ark_dir),
        "benchmarks": read_benchmarks(results),
    }


def fetch_remote(host, ark_dir, repo):
    # The script text goes to the remote python3 on stdin. Arguments are passed as
    # one list to ssh, so a quoted path cannot be split by the local shell.
    src = Path(__file__).read_text()
    remote = ["python3", "-I", "-", "--dump", "--ark-dir", ark_dir] + (["--repo", repo] if repo else [])
    proc = subprocess.run(["ssh", "-o", "BatchMode=yes", host, " ".join(shlex_quote(a) for a in remote)],
                          input=src, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.exit(f"ssh {host} failed ({proc.returncode}): {proc.stderr.strip() or 'no error text'}")
    lines = [l for l in proc.stdout.splitlines() if l.startswith("{")]
    if not lines:
        sys.exit(f"ssh {host}: no JSON in output. Is python3 installed there?")
    return json.loads(lines[-1])


def shlex_quote(arg):
    # Keep a leading ~ unquoted so the remote shell expands it to the remote home.
    if arg.startswith("~/"):
        return "~/" + "'" + arg[2:].replace("'", "'\\''") + "'"
    return "'" + arg.replace("'", "'\\''") + "'"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-o", "--output", default="~/.claude/architekton/viewer.html")
    ap.add_argument("--open", action="store_true", help="open the file in the default browser")
    ap.add_argument("--host", help="read the data from this ssh host instead of this machine")
    ap.add_argument("--ark-dir", default=DEFAULT_ARK_DIR, help="architekton data dir (on HOST with --host)")
    ap.add_argument("--repo", default=None, help="repo root holding tests/benchmarks/results (on HOST with --host). Benchmarks are skipped if omitted with --host.")
    ap.add_argument("--dump", action="store_true", help="print the collected data as one JSON line and exit")
    args = ap.parse_args()

    if args.dump:
        print(json.dumps(build_data(args.ark_dir, args.repo), separators=(",", ":")))
        return 0

    if args.host:
        data = fetch_remote(args.host, args.ark_dir, args.repo)
    else:
        data = build_data(args.ark_dir, args.repo or DEFAULT_REPO)

    # "</" would end the script block early if it appeared inside embedded text.
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    template = (HERE / "ark_viewer.template.html").read_text()
    out = Path(args.output).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template.replace("/*__DATA__*/null", blob))
    src = f"host {args.host}" if args.host else "this machine"
    print(f"wrote {out} ({out.stat().st_size // 1024} KiB) from {src}: "
          f"{len(data['journal'])} journal rows, {len(data['sessions'])} sessions, "
          f"{len(data['benchmarks'])} benchmark runs")
    if args.open:
        webbrowser.open(out.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
