"""Regression test for the UnboundLocalError in get_settings().

Bug: when ``BUTLER_BACKUP_KEY`` is empty (the default during a fresh
install, before the user edits backend/.env), ``import os`` was scoped
inside the ``if s.butler_backup_key:`` branch but ``os.environ.setdefault``
ran unconditionally outside it. Python treats ``os`` as a local variable
for the entire function the moment ANY ``import os`` appears at function
scope, so the unconditional use raised UnboundLocalError.

This test reproduces the exact failure mode reported in the wild:
fresh checkout, no backup key configured, no DB, just instantiating
the settings module.
"""
from __future__ import annotations


def test_get_settings_works_with_empty_backup_key(monkeypatch):
    """Fresh install with empty BUTLER_BACKUP_KEY must not raise."""
    # Simulate a brand-new install: no backup key anywhere.
    monkeypatch.delenv("BUTLER_BACKUP_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "dev")

    # Force a fresh load — bypass any lru_cache from other tests.
    from app.core import config as config_module
    config_module.get_settings.cache_clear()

    # The bug: this raised UnboundLocalError before the fix.
    settings = config_module.get_settings()

    # Sanity: defaults are sane.
    assert settings.app_env == "dev"
    assert settings.butler_backup_key == ""

    # Sanity: BUTLER_BACKUP_DIR was still written (unconditional).
    import os
    assert "BUTLER_BACKUP_DIR" in os.environ


def test_get_settings_writes_backup_key_when_set(monkeypatch):
    """When a key IS configured, it must be re-exported to os.environ."""
    monkeypatch.setenv("BUTLER_BACKUP_KEY", "test-fernet-key-not-real")
    monkeypatch.setenv("APP_ENV", "dev")

    from app.core import config as config_module
    config_module.get_settings.cache_clear()

    config_module.get_settings()

    import os
    assert os.environ["BUTLER_BACKUP_KEY"] == "test-fernet-key-not-real"
    assert "BUTLER_BACKUP_DIR" in os.environ
