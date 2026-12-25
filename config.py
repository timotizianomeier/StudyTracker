"""Persistent JSON config for user preferences not stored in the DB."""

import json
import os
import tempfile

CONFIG_PATH = os.path.expanduser("~/.pomodoro_tracker_config.json")
# Kept apart from the settings so the background check never rewrites them.
UPDATE_CHECK_PATH = os.path.expanduser("~/.pomodoro_tracker_update_check")
# Written by the update helper: the version it could not install.
UPDATE_FAILED_PATH = os.path.expanduser("~/.pomodoro_tracker_update_failed")

# Daily schedule goals: start work before START_BY, wrap up by END_BY.
DEFAULT_START_BY = "09:00"
DEFAULT_END_BY   = "18:00"

DEFAULT_BLOCKED_APPS = [
    "WhatsApp",
    "Mail",
    "Messages",
    "Slack",
    "Discord",
    "Telegram",
    "Microsoft Teams",
    "Microsoft Outlook",
    "Mimestream",
    "Spark",
]


def _load() -> dict:
    """Return the saved settings, or {} if the file is missing or unusable."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_atomic(path: str, text: str) -> None:
    """Replace ``path`` in one step, so readers never see a partial file."""
    path = os.path.realpath(path)
    fd, tmp = tempfile.mkstemp(
        prefix=os.path.basename(path) + ".", dir=os.path.dirname(path)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _save(data: dict) -> None:
    _write_atomic(CONFIG_PATH, json.dumps(data, indent=2))


def get_blocked_apps() -> list[str]:
    return _load().get("blocked_apps", list(DEFAULT_BLOCKED_APPS))


def is_app_blocking_enabled() -> bool:
    return _load().get("app_blocking_enabled", True)


def save_app_blocking_settings(enabled: bool, apps: list[str]) -> None:
    data = _load()
    data["app_blocking_enabled"] = enabled
    data["blocked_apps"] = apps
    _save(data)


def _valid_hhmm(value: object, fallback: str) -> str:
    """Return value if it is a well-formed 'HH:MM' string, else fallback."""
    if isinstance(value, str):
        parts = value.split(":")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            h, m = int(parts[0]), int(parts[1])
            if 0 <= h <= 23 and 0 <= m <= 59:
                return f"{h:02d}:{m:02d}"
    return fallback


def get_start_by() -> str:
    """Target time to have started work by, as 'HH:MM'."""
    return _valid_hhmm(_load().get("start_by"), DEFAULT_START_BY)


def get_end_by() -> str:
    """Target time to have finished work by, as 'HH:MM'."""
    return _valid_hhmm(_load().get("end_by"), DEFAULT_END_BY)


def save_schedule_goals(start_by: str, end_by: str) -> None:
    data = _load()
    data["start_by"] = _valid_hhmm(start_by, DEFAULT_START_BY)
    data["end_by"]   = _valid_hhmm(end_by, DEFAULT_END_BY)
    _save(data)


def get_last_update_check() -> float:
    """Return Unix timestamp of the last update check, or 0.0 if never checked."""
    try:
        with open(UPDATE_CHECK_PATH, encoding="utf-8") as f:
            return float(f.read())
    except (OSError, ValueError):
        return 0.0


def set_last_update_check(ts: float) -> None:
    _write_atomic(UPDATE_CHECK_PATH, f"{ts}\n")


def get_failed_update_version() -> str | None:
    """Return the version whose one-click install last failed, if any."""
    try:
        with open(UPDATE_FAILED_PATH, encoding="utf-8") as f:
            return f.read().strip() or None
    except (OSError, ValueError):
        return None
