"""Runtime self-check. Stdlib only, no network, finishes in well under a second.

Each check returns (status, label, detail, fix). Status is "ok", "warn" or "fail".
"""
import os
import shutil
import sys
import time
from pathlib import Path

from arkitekton import config, pathfix

WRAPPER_MARKERS = ("arkitekton-wrapper", "architekton-wrapper")  # the old spelling is still a wrapper


def _brain_home():
    return Path(config.get_claude_dir()) / "arkitekton"


def _first_claude():
    return shutil.which("claude")


def _is_wrapper(path):
    try:
        with open(path, "r", errors="replace") as handle:
            head = handle.read(400)
        return any(marker in head for marker in WRAPPER_MARKERS)
    except OSError:
        return False


def check_python():
    ok = sys.version_info >= (3, 9)
    return ("ok" if ok else "fail", "python >= 3.9", sys.version.split()[0], "install Python 3.9 or newer")


def check_version():
    from arkitekton.version import display_version
    version = display_version()
    return ("ok" if version != "unknown" else "warn", "arkitekton version", version, "re-run: bash scripts/install.sh --yes")


def check_wrapper_first():
    found = _first_claude()
    if not found:
        return ("fail", "claude on PATH", "not found", "install Claude Code, then re-run the installer")
    if _is_wrapper(found):
        return ("ok", "wrapper is first on PATH", found, "")
    return (
        "fail", "wrapper is first on PATH", f"'claude' resolves to {found}",
        f"put {pathfix.wrapper_dir()} first on PATH: run arkitekton-doctor --fix, then open a new shell. "
        "If it still fails, a later profile line or tool setup puts another claude dir first.",
    )


def check_profile_path():
    dupes = [f"{path} has {count}" for path, count in pathfix.profiles_needing_fix()]
    if dupes:
        return ("warn", "wrapper dir added to shell profile once", "; ".join(dupes), "run: arkitekton-doctor --fix")
    return ("ok", "wrapper dir added to shell profile once", "", "")


def check_live_path():
    entries = [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    repeats = sorted({entry for entry in entries if entries.count(entry) > 1})
    if repeats:
        return (
            "warn", "PATH has no repeated entries", "repeated: " + ", ".join(repeats),
            "open a new shell (a running shell keeps its PATH; --fix only edits the profile files)",
        )
    return ("ok", "PATH has no repeated entries", "", "")


def check_real_claude():
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / "claude"
        if candidate.is_file() and os.access(candidate, os.X_OK) and not _is_wrapper(candidate):
            return ("ok", "real claude binary found", str(candidate), "")
    recorded = _brain_home() / "real-claude"
    if recorded.is_file() and os.access(recorded.read_text().strip(), os.X_OK):
        return ("ok", "real claude binary found", recorded.read_text().strip(), "")
    return ("fail", "real claude binary found", "only the wrapper is on PATH", "install Claude Code")


def check_config():
    try:
        cfg = config.load()
        model, source = config.resolve_model()
    except Exception as error:
        return ("fail", "config loads and a model resolves", str(error), "run: arkitekton-configure, or restore with advisor.py restore")
    state = "on" if config.is_enabled(cfg) else "OFF (toggle on to enable)"
    return ("ok" if config.is_enabled(cfg) else "warn", "config loads and a model resolves", f"{model} ({source}), arkitekton {state}", "advisor.py toggle on")


def check_hooks():
    settings = Path(config.get_claude_dir()) / "settings.json"
    try:
        text = settings.read_text()
    except OSError:
        return ("fail", "hooks registered in settings.json", f"cannot read {settings}", "re-run: bash scripts/install.sh --yes")
    missing = [name for name in ("arkitekton-warn.sh", "cost-journal.sh") if name not in text]
    if missing:
        return ("fail", "hooks registered in settings.json", "missing: " + ", ".join(missing), "re-run: bash scripts/install.sh --yes")
    return ("ok", "hooks registered in settings.json", "warn and journal", "")


def check_journal_writable():
    home = _brain_home()
    try:
        home.mkdir(parents=True, exist_ok=True)
        probe = home / ".doctor-probe"
        probe.write_text("x")
        probe.unlink()
    except OSError as error:
        return ("fail", "journal directory writable", str(error), f"fix permissions on {home}")
    return ("ok", "journal directory writable", str(home), "")


def check_wrapper_errors():
    log = _brain_home() / "wrapper-errors.log"
    try:
        age = time.time() - log.stat().st_mtime
    except OSError:
        return ("ok", "no recent wrapper errors", "", "")
    if age < 86400:
        return ("warn", "no recent wrapper errors", f"{log} changed {int(age // 60)} min ago", f"read: tail -20 {log}")
    return ("ok", "no recent wrapper errors", "", "")


CHECKS = (
    check_version, check_python, check_wrapper_first, check_real_claude, check_profile_path,
    check_live_path, check_config, check_hooks, check_journal_writable, check_wrapper_errors,
)


def run_checks():
    return [check() for check in CHECKS]


def run_doctor(args):
    if getattr(args, "fix", False):
        fixed = [pathfix.fix_profile(path) for path, _ in pathfix.profiles_needing_fix()]
        for message in filter(None, fixed):
            print(f"  fixed: {message}")
        if not any(fixed):
            print("  nothing to fix in shell profiles")
        print()
    results = run_checks()
    failed = [r for r in results if r[0] == "fail"]
    flagged = [r for r in results if r[0] != "ok"]
    if args.quiet:
        for status, label, detail, fix in flagged:
            # Labels state the passing condition, so name the line as a failed check.
            print(f"[arkitekton] {status.upper()}: check failed: {label} ({detail}). Fix: {fix}", file=sys.stderr)
        return 1 if failed else 0
    for status, label, detail, fix in results:
        mark = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}[status]
        print(f"  {mark}  {label}" + (f"  ({detail})" if detail else ""))
        if status != "ok" and fix:
            print(f"        fix: {fix}")
    print()
    print("all checks passed" if not flagged else f"{len(failed)} failed, {len(flagged) - len(failed)} warnings")
    return 1 if failed else 0


def bypass_notice(session_id):
    """For the warn hook: a once-per-session notice when the session did not start through the wrapper.

    Returns the notice text, or None. The wrapper exports ARKITEKTON_MODEL, so its absence
    means claude was started by some other path (and no model was selected for this session).
    """
    if os.environ.get("ARKITEKTON_MODEL") or os.environ.get("ARKITEKTON_DISABLE") == "1":
        return None
    stamp_dir = _brain_home() / "state"
    stamp = stamp_dir / f"bypass-{session_id or 'unknown'}"
    try:
        if stamp.exists():
            return None
        stamp_dir.mkdir(parents=True, exist_ok=True)
        stamp.write_text("")
        for old in stamp_dir.glob("bypass-*"):
            if time.time() - old.stat().st_mtime > 7 * 86400:
                old.unlink()
    except OSError:
        return None
    return (
        "[arkitekton] This session was not started through the arkitekton wrapper, so no model "
        "was selected for it. Run `arkitekton-doctor` to find out why."
    )
