"""Lightweight rotating file logger for StudyTracker."""

import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.expanduser("~/Library/Logs/StudyTracker")
LOG_PATH = os.path.join(LOG_DIR, "app.log")

_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_configured_loggers: set[str] = set()


def ensure_log_file() -> str:
    """Create the log directory and file if they do not exist, and return the path."""
    os.makedirs(LOG_DIR, exist_ok=True)
    if not os.path.exists(LOG_PATH):
        open(LOG_PATH, "a", encoding="utf-8").close()
    return LOG_PATH


def get_logger(name: str = "StudyTracker") -> logging.Logger:
    """Return a logger writing to ``~/Library/Logs/StudyTracker/app.log``."""
    logger = logging.getLogger(name)
    if name in _configured_loggers or logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        ensure_log_file()
        handler: logging.Handler = RotatingFileHandler(
            LOG_PATH,
            maxBytes=512 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter(_FORMAT))
    except Exception:
        handler = logging.NullHandler()

    logger.addHandler(handler)
    _configured_loggers.add(name)
    return logger
