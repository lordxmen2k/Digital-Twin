"""Structured logging setup.

Besides wiring structlog and stdlib logging, this module installs a
redaction layer: the credentials configured for the app (Telegram bot
token, MiniMax API key, backup key, JWT secret, database passwords) are
stripped from log records before they reach any sink.

The Telegram token is the important one. python-telegram-bot talks to
Telegram over httpx, and httpx logs the full request URL at INFO level.
The bot token is part of that URL, so an unfiltered bot prints a live
credential to stdout on every single poll -- and that token grants full
control of the bot.
"""
from __future__ import annotations

import logging
import re
import sys

import structlog

from app.core.config import get_settings

REDACTION = "[REDACTED]"

# Credentials embedded in a URL, e.g. postgresql+asyncpg://user:pw@host/db
_URL_CREDENTIAL_RE = re.compile(
    r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.\-]*://)(?P<user>[^:/@\s]+):(?P<pw>[^@\s]+)@"
)

# Settings whose value is itself a credential.
_SECRET_FIELDS = (
    "telegram_bot_token",
    "minimax_api_key",
    "jwt_secret",
    "butler_backup_key",
)

# Shorter values would match innocent substrings (a database password of
# "twin" would rewrite every "twin-backend" path in the log). URL
# credentials are handled by pattern instead, so they are not affected.
_MIN_SECRET_LEN = 8


def _collect_secrets() -> list[str]:
    """Gather literal secret strings that must never be logged."""
    try:
        settings = get_settings()
    except Exception:  # pragma: no cover - settings not resolvable yet
        return []

    secrets: list[str] = []
    for field in _SECRET_FIELDS:
        value = getattr(settings, field, "")
        if isinstance(value, str) and len(value) >= _MIN_SECRET_LEN:
            secrets.append(value)
    return secrets


def _redact_text(text: str, secrets: list[str]) -> str:
    """Remove literal secrets and URL credentials from a string."""
    if not isinstance(text, str) or not text:
        return text
    for secret in secrets:
        # Short values would match innocent substrings (a database password
        # of "twin" would rewrite every "twin-backend" path in the log).
        # The guard lives here, at the single point where redaction happens,
        # so no caller can bypass it by passing secrets in directly.
        if len(secret) < _MIN_SECRET_LEN:
            continue
        if secret in text:
            text = text.replace(secret, REDACTION)
    return _URL_CREDENTIAL_RE.sub(
        lambda m: f"{m.group('scheme')}{m.group('user')}:{REDACTION}@", text
    )


class SecretRedactingFilter(logging.Filter):
    """Strip configured secrets out of log records before they are written.

    The filter mutates the record in place, so it works for the message
    template, for formatting arguments, and for traceback text.
    """

    def __init__(self, secrets: list[str] | None = None) -> None:
        super().__init__()
        self._secrets = list(secrets) if secrets is not None else _collect_secrets()

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact_text(record.msg, self._secrets)

        if isinstance(record.args, dict):
            record.args = {
                key: (_redact_text(value, self._secrets) if isinstance(value, str) else value)
                for key, value in record.args.items()
            }
        elif isinstance(record.args, tuple):
            record.args = tuple(
                _redact_text(value, self._secrets) if isinstance(value, str) else value
                for value in record.args
            )

        if record.exc_info:
            if not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = _redact_text(record.exc_text, self._secrets)
        elif record.exc_text:
            record.exc_text = _redact_text(record.exc_text, self._secrets)

        if record.stack_info:
            record.stack_info = _redact_text(record.stack_info, self._secrets)

        return True


def _redact_structlog_event(
    logger: object, method_name: str, event_dict: dict
) -> dict:
    """structlog processor: redact secrets from every string in the event."""
    secrets = _collect_secrets()
    for key, value in list(event_dict.items()):
        if isinstance(value, str):
            event_dict[key] = _redact_text(value, secrets)
    return event_dict


def _install_redaction_filter() -> None:
    """Attach the redaction filter to every handler currently installed."""
    redactor = SecretRedactingFilter()
    targets: list[logging.Logger] = [logging.getLogger()]
    for logger in list(logging.root.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            targets.append(logger)

    for logger in targets:
        for handler in list(logger.handlers):
            if not any(isinstance(f, SecretRedactingFilter) for f in handler.filters):
                handler.addFilter(redactor)


def setup_logging() -> None:
    """Configure structlog for the whole app."""
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    # Standard library logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
    )

    # httpx logs every request URL at INFO. For the Telegram poller that is
    # one line per poll and it contains the bot token, so drop it to WARNING.
    # The redaction filter below is the backstop for anything else that
    # logs a URL.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    _install_redaction_filter()

    # structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.set_exc_info,
            _redact_structlog_event,
            structlog.dev.ConsoleRenderer(colors=True),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Get a structured logger."""
    return structlog.get_logger(name)
