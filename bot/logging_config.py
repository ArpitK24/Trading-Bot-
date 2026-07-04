"""Centralized logging configuration for the trading bot.

Logs are written to both a rotating file and stdout. The format is
structured (timestamp, level, logger, message) so it stays useful
without being noisy. Sensitive fields like API secrets are masked.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import re
from pathlib import Path
from typing import Optional


# Patterns that look like API secrets we never want to log in cleartext.
_SECRET_PATTERNS = [
    re.compile(r"(api_key[\"'=:\s]+)([A-Za-z0-9_\-]+)", re.IGNORECASE),
    re.compile(r"(api_secret[\"'=:\s]+)([A-Za-z0-9_\-]+)", re.IGNORECASE),
    re.compile(r"(signature[\"'=:\s]+)([A-Za-z0-9_\-]+)", re.IGNORECASE),
]


def _scrub(message: str) -> str:
    """Mask anything that looks like a credential in a log message."""
    for pattern in _SECRET_PATTERNS:
        message = pattern.sub(r"\1***REDACTED***", message)
    return message


class RedactingFilter(logging.Filter):
    """A logging filter that redacts likely secrets from log records.

    The filter scrubs the formatted message (``record.msg``) **and** scrubs
    each individual ``record.args`` element. We scrub args as strings *only*
    when they really look like secrets (long alphanumeric tokens), so we do
    not corrupt dicts / lists / numbers passed as structured arguments.
    """

    _LONG_TOKEN = re.compile(r"^[A-Za-z0-9_\-]{16,}$")

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401
        if isinstance(record.msg, str):
            record.msg = _scrub(record.msg)

        if record.args:
            new_args = []
            for arg in record.args:
                if isinstance(arg, str) and self._LONG_TOKEN.match(arg):
                    new_args.append("***REDACTED***")
                elif isinstance(arg, (dict, list, tuple, int, float, bool)) or arg is None:
                    new_args.append(arg)
                else:
                    new_args.append(_scrub(str(arg)))
            record.args = tuple(new_args)
        return True


def setup_logging(
    log_dir: str | os.PathLike = "logs",
    log_file: str = "bot.log",
    level: int = logging.INFO,
    console_level: Optional[int] = None,
) -> logging.Logger:
    """Configure root logger with file + console handlers.

    Parameters
    ----------
    log_dir:
        Directory where the rotating log file lives.
    log_file:
        Filename for the log file inside ``log_dir``.
    level:
        Minimum level captured by the file handler.
    console_level:
        Minimum level printed to stdout. Defaults to ``level`` if omitted.
    """
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    # If the user already passed a path (e.g. "logs/demo.log"), respect it;
    # otherwise treat the file as relative to log_dir.
    log_file_path = Path(log_file)
    if log_file_path.is_absolute() or log_file_path.parent != Path("."):
        full_path = log_file_path
        full_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        full_path = log_path / log_file

    root = logging.getLogger()
    root.setLevel(min(level, console_level or level))

    # Idempotent setup: avoid double handlers on repeated calls.
    if any(getattr(h, "_bot_handler", False) for h in root.handlers):
        return logging.getLogger("trading_bot")

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.handlers.RotatingFileHandler(
        full_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(RedactingFilter())
    file_handler._bot_handler = True  # type: ignore[attr-defined]

    console_handler = logging.StreamHandler()
    console_handler.setLevel(console_level or level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(RedactingFilter())
    console_handler._bot_handler = True  # type: ignore[attr-defined]

    root.addHandler(file_handler)
    root.addHandler(console_handler)

    # Tame chatty third-party loggers.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("binance").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    return logging.getLogger("trading_bot")


def get_logger(name: str = "trading_bot") -> logging.Logger:
    """Return a child logger of the configured root logger."""
    return logging.getLogger(name)
