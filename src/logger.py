"""Logging setup. All logs go to stderr + logs/autopost.log.

Secrets are never logged directly; use ``src.config.mask`` if you must show one.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = _ROOT / "logs"
_configured = False


class _SecretFilter(logging.Filter):
    """Belt-and-braces: redact anything that looks like a long access token."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            msg = record.getMessage()
        except Exception:
            return True
        if "access_token=" in msg:
            import re

            record.msg = re.sub(r"access_token=[^&\s]+", "access_token=***", msg)
            record.args = ()
        return True


def get_logger(name: str = "fb-autopost") -> logging.Logger:
    global _configured
    logger = logging.getLogger(name)
    if _configured:
        return logger

    LOG_DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(fmt)

    fileh = logging.FileHandler(LOG_DIR / "autopost.log", encoding="utf-8")
    fileh.setFormatter(fmt)

    root = logging.getLogger("fb-autopost")
    root.setLevel(logging.INFO)
    root.addHandler(stream)
    root.addHandler(fileh)
    root.addFilter(_SecretFilter())
    _configured = True
    return logger
