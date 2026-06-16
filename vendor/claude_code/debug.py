"""
debug.py — simple logging wrapper for claude_code.

All loggers produced here live under the `claude_code.*` namespace so that
callers can control verbosity with a single root-logger level change.
"""

from __future__ import annotations

import logging

_ROOT_LOGGER_NAME = "claude_code"
_DEFAULT_LOGGER_NAME = f"{_ROOT_LOGGER_NAME}.default"

_DEFAULT_FORMAT = (
    "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)


def get_logger(name: str) -> logging.Logger:
    """Return a :class:`logging.Logger` namespaced under ``claude_code.``."""
    if not name.startswith(_ROOT_LOGGER_NAME + "."):
        name = f"{_ROOT_LOGGER_NAME}.{name}"
    return logging.getLogger(name)


def enable_debug() -> None:
    """Configure the root ``claude_code`` logger for DEBUG output to stderr."""
    root = logging.getLogger(_ROOT_LOGGER_NAME)
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter(_DEFAULT_FORMAT))
        root.addHandler(handler)
    root.setLevel(logging.DEBUG)


def log_debug(msg: str, **kwargs: object) -> None:
    """Log *msg* at DEBUG level on the default claude_code logger.

    Extra keyword arguments are interpolated into the message via ``%``-style
    formatting so that the log record is cheap when the level is not enabled.
    """
    logger = logging.getLogger(_DEFAULT_LOGGER_NAME)
    if kwargs:
        logger.debug(msg, *list(kwargs.values()))
    else:
        logger.debug(msg)
