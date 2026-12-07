"""Logging to the local application folder."""
from __future__ import annotations

import logging
import logging.handlers

from . import paths

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
_configured = False


def setup(level: int = logging.INFO) -> logging.Logger:
    global _configured
    logger = logging.getLogger("friday")
    if _configured:
        return logger
    logger.setLevel(level)
    logger.propagate = False
    try:
        log_dir = paths.ensure_dir(paths.log_dir())
        handler = logging.handlers.RotatingFileHandler(
            log_dir / "friday.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(_FORMAT))
        logger.addHandler(handler)
    except OSError:
        pass
    stream = logging.StreamHandler()
    stream.setFormatter(logging.Formatter(_FORMAT))
    logger.addHandler(stream)
    _configured = True
    return logger


def get(name: str) -> logging.Logger:
    return logging.getLogger(f"friday.{name}")
