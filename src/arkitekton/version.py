"""Display version: MAJOR.MINOR.PATCH+SHORTHASH (SemVer build metadata, 7-char abbreviated commit hash)."""
from pathlib import Path

from arkitekton import config


def display_version():
    """Read the VERSION file the installer wrote beside lib/. Returns "unknown" when it is missing."""
    path = Path(config.get_claude_dir()) / "arkitekton" / "VERSION"
    try:
        return path.read_text().strip() or "unknown"
    except OSError:
        return "unknown"
