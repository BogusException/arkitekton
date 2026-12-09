"""Keeps the wrapper directory in each shell profile to one PATH prepend.

A prepend line is a single-directory form such as `export PATH="$HOME/bin:$PATH"`. Every spelling
of the wrapper directory counts (`$HOME/bin`, `${HOME}/bin`, `~/bin`, the absolute path), so the
installer and the doctor agree on what is already there. Lines that prepend several directories
belong to the user and are never touched.

Usage: python3 -m arkitekton.pathfix count FILE | fix FILE
"""
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

PROFILES = (".bashrc", ".zshrc", ".profile")
MARKER = "# arkitekton: put wrapper before system claude"
PREPEND = re.compile(r"""^\s*export\s+PATH=(["']?)([^:"'\s]+):\$PATH\1\s*$""")


def wrapper_dir():
    return os.path.normpath(os.environ.get("ARKITEKTON_BIN_DIR") or str(Path.home() / "bin"))


def _expand(entry, home):
    for token in ("${HOME}", "$HOME", "~"):
        if entry.startswith(token):
            entry = home + entry[len(token):]
            break
    return os.path.normpath(entry)


def prepend_lines(text):
    """Return the zero-based indexes of lines that prepend the wrapper directory."""
    home, target = str(Path.home()), wrapper_dir()
    hits = []
    for index, line in enumerate(text.splitlines()):
        match = PREPEND.match(line)
        if match and _expand(match.group(2), home) == target:
            hits.append(index)
    return hits


def dedupe_text(text):
    """Keep the last prepend line, drop the earlier ones and their marker comment. Return (text, removed)."""
    lines = text.splitlines(keepends=True)
    hits = prepend_lines(text)
    if len(hits) <= 1:
        return text, 0
    drop = set(hits[:-1])
    drop |= {i - 1 for i in drop if i > 0 and lines[i - 1].strip() == MARKER}
    kept = "".join(line for index, line in enumerate(lines) if index not in drop)
    return kept, len(hits) - 1


def _backup(path):
    backups = path.parent / "backups"
    backups.mkdir(mode=0o700, exist_ok=True)
    backups.chmod(0o700)
    backup = backups / f"{path.name}.{datetime.now():%Y%m%d-%H%M%S-%f}.bak"
    shutil.copy2(path, backup)
    if backup.read_bytes() != path.read_bytes():
        raise OSError(f"backup verification failed for {path}")
    return backup


def fix_profile(path):
    """Remove duplicate prepend lines from one file. Return a message, or None when nothing changed."""
    path = Path(path)
    original = path.read_text(errors="replace")
    fixed, removed = dedupe_text(original)
    if not removed:
        return None
    backup = _backup(path)
    path.write_text(fixed)
    if len(prepend_lines(path.read_text(errors="replace"))) != 1:
        path.write_text(original)
        raise OSError(f"{path} still has duplicate lines after the fix; restored from {backup}")
    return f"{path}: removed {removed} duplicate line(s), backup {backup}"


def profiles_needing_fix(home=None):
    home = Path(home) if home else Path.home()
    found = []
    for name in PROFILES:
        path = home / name
        if path.is_file():
            count = len(prepend_lines(path.read_text(errors="replace")))
            if count > 1:
                found.append((path, count))
    return found


def main(argv):
    if len(argv) != 2 or argv[0] not in ("count", "fix"):
        print("usage: python3 -m arkitekton.pathfix count|fix FILE", file=sys.stderr)
        return 2
    action, path = argv
    if action == "count":
        print(len(prepend_lines(Path(path).read_text(errors="replace"))))
        return 0
    message = fix_profile(path)
    print(message or f"{path}: no duplicates")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
