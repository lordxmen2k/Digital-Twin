"""Tests for log secret redaction.

The Telegram bot token used to be printed to stdout on every poll because
httpx logs full request URLs at INFO level. These tests pin the fix.
"""
from __future__ import annotations

import io
import logging

import pytest

from app.core.logging import (
    REDACTION,
    SecretRedactingFilter,
    _redact_structlog_event,
    _redact_text,
)

TOKEN = "8610707908:AAHc_y7I2mKA-t02dvdiDnlPGeKw82Z8IyE"
API_KEY = "sk-api-abcdefghijklmnopqrstuvwxyz0123456789"


def _record(msg, args=None, exc_info=None):
    if isinstance(args, dict):
        # logging.LogRecord expects the mapping wrapped in a tuple, the way
        # Logger._log passes *args through.
        args = (args,)
    return logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=args,
        exc_info=exc_info,
    )


class TestRedactText:
    def test_literal_secret_is_replaced(self):
        out = _redact_text(f"https://api.telegram.org/bot{TOKEN}/getUpdates", [TOKEN])
        assert TOKEN not in out
        assert REDACTION in out

    def test_url_password_is_replaced(self):
        url = "postgresql+asyncpg://twin:supersecret@postgres:5432/twin"
        out = _redact_text(url, [])
        assert "supersecret" not in out
        assert "postgres:5432/twin" in out

    def test_url_without_credentials_is_untouched(self):
        url = "https://api.telegram.org/bot/getUpdates"
        assert _redact_text(url, []) == url

    def test_short_secret_is_not_applied(self):
        # A 5-char secret would rewrite innocent substrings like
        # "twin-backend" -- short values must not be literal-redacted.
        out = _redact_text("twin-backend started", ["twin"])
        assert out == "twin-backend started"

    def test_empty_text_is_safe(self):
        assert _redact_text("", [TOKEN]) == ""


class TestSecretRedactingFilter:
    def test_message_is_redacted(self):
        rec = _record(f"POST https://api.telegram.org/bot{TOKEN}/getUpdates")
        SecretRedactingFilter([TOKEN]).filter(rec)
        assert TOKEN not in rec.getMessage()
        assert REDACTION in rec.getMessage()

    def test_dict_args_are_redacted(self):
        rec = _record("request %s", {"url": f"/bot{TOKEN}/x"})
        SecretRedactingFilter([TOKEN]).filter(rec)
        assert TOKEN not in rec.getMessage()

    def test_tuple_args_are_redacted(self):
        rec = _record("request %s", (f"/bot{TOKEN}/x",))
        SecretRedactingFilter([TOKEN]).filter(rec)
        assert TOKEN not in rec.getMessage()

    def test_non_string_args_survive(self):
        rec = _record("count %d", (42,))
        SecretRedactingFilter([TOKEN]).filter(rec)
        assert rec.getMessage() == "count 42"

    def test_traceback_text_is_redacted(self):
        try:
            raise RuntimeError(f"failed calling https://api.telegram.org/bot{TOKEN}/x")
        except RuntimeError:
            import sys

            rec = _record("boom", exc_info=sys.exc_info())
        SecretRedactingFilter([TOKEN]).filter(rec)
        assert TOKEN not in rec.exc_text

    def test_filter_always_returns_true(self):
        rec = _record("plain")
        assert SecretRedactingFilter([TOKEN]).filter(rec) is True


class TestStructlogRedaction:
    def test_event_values_are_redacted(self):
        event = {"event": "tts_call", "url": f"/bot{TOKEN}/x"}
        out = _redact_structlog_event(None, "info", dict(event))
        assert TOKEN not in out["url"]
        assert TOKEN not in out["event"]

    def test_non_string_values_survive(self):
        out = _redact_structlog_event(None, "info", {"count": 7, "ok": True})
        assert out["count"] == 7
        assert out["ok"] is True


class TestSetupLoggingInstallsFilter:
    def test_root_handler_has_redactor(self):
        from app.core.logging import setup_logging

        setup_logging()
        root = logging.getLogger()
        assert any(
            isinstance(f, SecretRedactingFilter)
            for h in root.handlers
            for f in h.filters
        )

    def test_httpx_logger_is_not_info(self):
        from app.core.logging import setup_logging

        setup_logging()
        assert logging.getLogger("httpx").level >= logging.WARNING

    def test_end_to_end_token_never_reaches_the_sink(self):
        """The real defect: an httpx-style log line must not print the token."""
        from app.core.logging import setup_logging

        setup_logging()
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler.addFilter(SecretRedactingFilter([TOKEN]))
        logger = logging.getLogger("httpx.test")
        logger.handlers = [handler]
        logger.propagate = False
        logger.setLevel(logging.INFO)

        logger.info("HTTP Request: POST https://api.telegram.org/bot%s/getUpdates", TOKEN)

        assert TOKEN not in stream.getvalue()
        assert REDACTION in stream.getvalue()
