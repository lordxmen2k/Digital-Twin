"""Scoped stub installation for tests that need sandboxed imports.

Several test modules in this suite load a service file directly with
`importlib` so it can be imported without the full app dependency graph.
To do that they install stubs into `sys.modules`.

The trap: `sys.modules` is PROCESS-WIDE. `sqlalchemy.select`,
`sqlalchemy.ext.asyncio.AsyncSession` and the `app.*` packages are shared
by every test in the run. A stub installed at import time and never removed
stays installed, so every test collected AFTER that module gets
`select(...) -> None` and a hollow `app` package.

That is not a hypothetical: it was the cause of 155 failures in this suite
that had nothing to do with the code under test.

This module provides the fix: install the stubs, load the modules, then
put `sys.modules` back exactly as it was.
"""
from __future__ import annotations

import sys
import types


class _Missing:
    """Sentinel for 'this name was not in sys.modules'."""

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "<missing>"


MISSING = _Missing()


class Sandbox:
    """Track and restore the `sys.modules` entries a test touches."""

    def __init__(self) -> None:
        self._modules: dict[str, object] = {}
        self._attrs: dict[str, dict[str, object]] = {}

    # -- module entries -------------------------------------------------
    def install(self, name: str, module: types.ModuleType) -> types.ModuleType:
        """Register `module` under `name`, remembering the previous value."""
        if name not in self._modules:
            self._modules[name] = sys.modules.get(name, MISSING)
        sys.modules[name] = module
        return module

    def stub(self, name: str) -> types.ModuleType:
        """Install an empty stub module under `name`."""
        return self.install(name, types.ModuleType(name))

    def ensure(self, names: list[str]) -> None:
        """Install empty stubs for `names` that are not already present."""
        for n in names:
            if n not in sys.modules:
                self.stub(n)

    # -- attributes on real modules --------------------------------------
    def patch(self, module_name: str, **attrs: object) -> None:
        """Temporarily set attributes on an already-imported module."""
        module = self._import(module_name)
        saved = self._attrs.setdefault(module_name, {})
        for key, value in attrs.items():
            if key not in saved:
                saved[key] = getattr(module, key, MISSING)
            setattr(module, key, value)

    @staticmethod
    def _import(module_name: str):
        """Import a module, registering it for restore if it was new."""
        if module_name not in sys.modules:
            import importlib

            importlib.import_module(module_name)
        return sys.modules[module_name]

    # -- teardown -------------------------------------------------------
    def restore(self) -> None:
        """Undo everything this sandbox changed."""
        for module_name, attrs in self._attrs.items():
            module = sys.modules.get(module_name)
            if module is None:
                continue
            for key, value in attrs.items():
                if value is MISSING:
                    if hasattr(module, key):
                        delattr(module, key)
                else:
                    setattr(module, key, value)
        self._attrs.clear()

        for name, previous in self._modules.items():
            if previous is MISSING:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
        self._modules.clear()
