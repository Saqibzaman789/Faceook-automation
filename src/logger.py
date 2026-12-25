"""Logging setup. All logs go to stderr + logs/autopost.log.

Secrets are never logged directly; use ``src.config.mask`` if you must show one.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

_ROOT = Path(os.getenv("FB_APP_ROOT") or Path(__file__).resolve().parent.parent)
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
    """Return a child logger of ``fb-autopost``.

    All modules use this helper, so every record propagates to the single
    configured parent. Older versions configured handlers on ``fb-autopost``
    but callers asked for unrelated names (``main``, ``reels``, ``fb`` ...),
    which silently dropped warnings such as a failed reel upload.
    """
    global _configured
    root = logging.getLogger("fb-autopost")
    if not _configured:
        LOG_DIR.mkdir(exist_ok=True)
        fmt = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(fmt)
        stream.addFilter(_SecretFilter())

        fileh = logging.FileHandler(LOG_DIR / "autopost.log", encoding="utf-8")
        fileh.setFormatter(fmt)
        fileh.addFilter(_SecretFilter())

        root.setLevel(logging.INFO)
        root.addHandler(stream)
        root.addHandler(fileh)
        # Handler filters above redact propagated records from child loggers;
        # a filter on the parent logger itself would not see them.
        root.propagate = False
        _configured = True

    if not name or name == "fb-autopost":
        return root
    return logging.getLogger(f"fb-autopost.{name}")
