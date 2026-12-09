"""Load and merge arkitekton config from global and project scope."""

import json
import os
from pathlib import Path

from arkitekton.schema_validator import validate as _schema_validate

DEFAULTS = {
    "enabled": True,
    "mode": "auto",
    "default_model": "sonnet",
    "backup_keep": 10,
    "models": {"haiku": "haiku", "sonnet": "sonnet", "opus": "opus", "fable": "fable", "mythos": "mythos"},
    "thresholds": {"light": 0.30, "heavy": 0.65},
    "pricing": {
        "mythos": {"input_per_1m":  8.00, "output_per_1m": 40.00},
        "fable":  {"input_per_1m":  8.00, "output_per_1m": 40.00},
        "opus":   {"input_per_1m":  4.00, "output_per_1m": 20.00},
        "sonnet": {"input_per_1m":  2.00, "output_per_1m": 10.00},
        "haiku":  {"input_per_1m":  0.10, "output_per_1m":  0.50},
    },
    "job": {
        "orchestrator_model":    "fable",
        "orchestrator_adapt":    True,
        "lean_context":          True,
        "worker_adapt":          True,
        "worker_promote_above":  0.60,
        "worker_model":          "haiku",
        "max_parallel":          4,
        "worker_timeout":        300,
        "worker_max_turns":      20,
        # Lean workers skip user allow rules. These read-only commands are allowed so an
        # inspect job works in any folder. Writes still need the project's own allow rules.
        "worker_allowed_tools":  ["Bash(git status)", "Bash(git status *)", "Bash(git log *)", "Bash(git diff *)", "Bash(git show *)", "Bash(git branch)", "Bash(git branch --show-current)", "Bash(git remote)", "Bash(git remote -v)", "Bash(git rev-parse *)", "Bash(ls)", "Bash(ls *)", "Bash(grep *)", "Bash(wc *)"],
        # Write mode: each task edits files in its own git worktree, merged only on green tests.
        "write_mode":            False,
        "test_command":          "",
        "lint_commands":         [],
        "write_timeout":         1800,
        "write_max_turns":       60,
        "orchestrator_preamble": "",
        "thinking_map":          {"haiku": "low", "sonnet": "med", "opus": "high", "fable": "ext", "mythos": "ext"},
        "worker_thinking":       "",
    },
    "savings": {
        "report": "turn",
        "baseline_model": "",
    },
    "tui": {
        "color":           True,
        "status_waiting":  "dim",
        "status_running":  "cyan",
        "status_complete": "green",
        "status_error":    "red",
        "status_skipped":  "yellow",
        "model_haiku":     "green",
        "model_sonnet":    "cyan",
        "model_opus":      "red",
        "model_fable":     "magenta",
        "model_mythos":    "magenta",
        "model_other":     "",
        "separator":       "dim",
        "row_bg":          "",
        "show_orchestrator": True,
    },
}
VALID_MODES = ("auto", "advisory")

_VALID_THINKING    = frozenset({"low", "med", "high", "ext"})
_THINKING_ALIASES  = frozenset({"medium", "normal", "moderate", "minimal", "minimum",
                                 "extreme", "max", "maximum", "extended", "ultra"})
_KNOWN_MODEL_FAMILIES = frozenset({"haiku", "sonnet", "opus", "fable", "mythos"})


def _warn(msg):
    import sys
    print(f"[arkitekton config] {msg}", file=sys.stderr)


def _looks_like_model(s):
    """Return True if s looks like a valid Claude model alias or full ID."""
    low = s.lower()
    return low in _KNOWN_MODEL_FAMILIES or low.startswith("claude-")


def _validate_job_config(job_cfg):
    """Emit warnings for suspicious values in the job config section. Never raises."""
    wthinking = job_cfg.get("worker_thinking", "")
    if wthinking:
        low = wthinking.lower()
        if low not in _VALID_THINKING and low not in _THINKING_ALIASES:
            _warn(
                f"job.worker_thinking: unknown thinking level '{wthinking}'; "
                f"valid: low, med, high, ext. Common aliases: medium=med, extreme/max=ext."
            )
        elif low in _THINKING_ALIASES:
            _ALIAS_MAP = {
                "medium": "med", "normal": "med", "moderate": "med",
                "minimal": "low", "minimum": "low",
                "extreme": "ext", "max": "ext", "maximum": "ext", "extended": "ext", "ultra": "ext",
            }
            normalized = _ALIAS_MAP.get(low, low)
            _warn(
                f"job.worker_thinking: '{wthinking}' is a known alias -- "
                f"it will be normalized to '{normalized}' at display time. "
                f"Update config to use the canonical label."
            )

    for tier, level in job_cfg.get("thinking_map", {}).items():
        if isinstance(level, str) and level:
            low = level.lower()
            if low not in _VALID_THINKING and low not in _THINKING_ALIASES:
                _warn(
                    f"job.thinking_map['{tier}']: unknown thinking level '{level}'; "
                    f"valid: low, med, high, ext"
                )

    for key in ("orchestrator_model", "worker_model"):
        val = job_cfg.get(key, "")
        if isinstance(val, str) and val and not _looks_like_model(val):
            _warn(
                f"job.{key}: '{val}' is not a recognized Claude model alias "
                f"(haiku, sonnet, opus, fable, mythos) or full model ID (e.g. claude-fable-5-2). "
                f"Workers will fail if the model is unavailable."
            )


class ConfigError(Exception):
    pass


def get_claude_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def get_global_config_path():
    return get_claude_dir() / "arkitekton" / "config.json"


def get_project_dir():
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())


def get_project_config_path(project_dir=None):
    return (project_dir or get_project_dir()) / ".claude" / "arkitekton.json"


def read_json(path):
    """Return the parsed JSON object at path, or {} when the file is missing."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path}: invalid JSON ({error})") from error
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a JSON object")
    return data


def load(project_dir=None):
    """Merge defaults, global config, then project config (later wins)."""
    merged = {key: dict(value) if isinstance(value, dict) else value for key, value in DEFAULTS.items()}
    for path in (get_global_config_path(), get_project_config_path(project_dir)):
        for key, value in read_json(path).items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key].update(value)
            else:
                merged[key] = value
    if merged["mode"] not in VALID_MODES:
        raise ConfigError(f"mode must be one of {VALID_MODES}, got {merged['mode']!r}")
    if isinstance(merged.get("job"), dict):
        _validate_job_config(merged["job"])
    for err in _schema_validate(merged):
        _warn(f"config validation: {err}")
    return merged


def is_enabled(config):
    return bool(config["enabled"]) and os.environ.get("ARKITEKTON_DISABLE") != "1"


def resolve_model(project_dir=None):
    """Return (model, source) for the session default.

    The source is a short label shown in the statusline: project (project .claude/settings.json),
    project config (project .claude/arkitekton.json), global (arkitekton config),
    settings (~/.claude/settings.json) or default.

    Walks the priority order from docs/architecture.md section 3, minus the
    explicit --model flag, which the wrapper handles before calling us.
    """
    project_dir = project_dir or get_project_dir()
    candidates = (
        ("project", read_json(project_dir / ".claude" / "settings.json").get("model")),
        ("project config", read_json(get_project_config_path(project_dir)).get("default_model")),
        ("global", read_json(get_global_config_path()).get("default_model")),
        ("settings", read_json(get_claude_dir() / "settings.json").get("model")),
    )
    model, source = DEFAULTS["default_model"], "default"
    for found_source, found_model in candidates:
        if isinstance(found_model, str) and found_model:
            model, source = found_model, found_source
            break
    # The model in ~/.claude/settings.json is usually whatever /model last set, not a decision
    # to pin. It and the built-in default give way to what the project looks like. A global
    # default_model, a project setting or a project config still pins.
    if source in ("default", "settings"):
        from arkitekton import fingerprint
        fp = fingerprint.detect(project_dir)
        if fp["tier"] is not None:
            return load(project_dir)["models"][fp["tier"]], "auto"
    return model, source


def set_global_enabled(should_enable):
    """Write enabled into the global config, keeping any other keys."""
    path = get_global_config_path()
    data = read_json(path)
    data["enabled"] = should_enable
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


_BACKUP_KEEP = 10


def _get_backup_keep() -> int:
    try:
        path = get_global_config_path()
        data = read_json(path) if path.exists() else {}
        v = data.get("backup_keep", _BACKUP_KEEP)
        return int(v) if isinstance(v, (int, float)) and int(v) >= 1 else _BACKUP_KEEP
    except Exception:
        return _BACKUP_KEEP


def _rotate_backups(path):
    """Copy path into config.backups/, then prune oldest beyond backup_keep."""
    import time
    backup_dir = path.parent / "config.backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d%H%M%S")
    backup = backup_dir / f"config.{stamp}.json"
    if path.exists():
        import shutil
        shutil.copy2(path, backup)
    keep = _get_backup_keep()
    backups = sorted(backup_dir.glob("config.*.json"))
    for old in backups[:-keep]:
        old.unlink(missing_ok=True)
    return backup


def save_global_config(data: dict) -> None:
    """Validate data, rotate a backup, then write to the global config path.

    Raises ConfigError if schema validation fails so the caller (TUI) can
    show the errors without writing a broken config.
    """
    errors = _schema_validate(data)
    if errors:
        raise ConfigError("config validation failed:\n  " + "\n  ".join(errors))
    path = get_global_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _rotate_backups(path)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _known_key(dotted):
    """True when dotted (such as job.worker_adapt) names a key in DEFAULTS."""
    node = DEFAULTS
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def _parse_value(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def set_global_value(dotted, raw):
    """Set one key (dotted path) in the global config. Returns the stored value.

    Raises ConfigError for a key that does not exist or a value the schema rejects.
    """
    if not _known_key(dotted):
        raise ConfigError(f"unknown key '{dotted}'. Run: arkitekton config show")
    value = _parse_value(raw)
    data = read_json(get_global_config_path())
    node = data
    parts = dotted.split(".")
    for part in parts[:-1]:
        if not isinstance(node.get(part), dict):
            node[part] = {}
        node = node[part]
    node[parts[-1]] = value
    save_global_config(data)
    return value


def unset_global_value(dotted):
    """Remove one key from the global config so the built-in default applies. True if it was set."""
    data = read_json(get_global_config_path())
    node = data
    parts = dotted.split(".")
    for part in parts[:-1]:
        node = node.get(part)
        if not isinstance(node, dict):
            return False
    if parts[-1] not in node:
        return False
    del node[parts[-1]]
    save_global_config(data)
    return True


def list_config_backups() -> list:
    """Return backup paths sorted newest to oldest."""
    backup_dir = get_global_config_path().parent / "config.backups"
    if not backup_dir.exists():
        return []
    return sorted(backup_dir.glob("config.*.json"), reverse=True)


def restore_config(backup_path=None) -> Path:
    """Restore global config from backup_path, or from the factory default.

    Returns the path that was restored from.
    """
    import shutil
    target = get_global_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if backup_path is None:
        factory = Path(__file__).parent.parent.parent / "config" / ".defaults" / "global.json"
        source = factory
    else:
        source = Path(backup_path)
    if not source.exists():
        raise ConfigError(f"restore source not found: {source}")
    _rotate_backups(target)
    shutil.copy2(source, target)
    return source
