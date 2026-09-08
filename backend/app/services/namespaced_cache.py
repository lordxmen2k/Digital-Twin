"""Namespaced cache (v5.9.0).

The v5.4.0 SharedCache is global per-process (or per-
Redis instance). All keys live in one flat namespace.
This is fine for a single instance but means that
in a multi-tenant install (v6.0+), different users
could theoretically collide on keys.

v5.9.0 wraps SharedCache with a per-namespace prefix
so:
- fact_store namespace is isolated from
  integration_cache namespace
- Different users get different namespaces via
  `with_namespace(f"u:{user_id}")`
- The key format is `namespace:original_key` so
  Redis clients can use KEYS pattern scanning
  safely

Hard rules (enforced + tested):
1. Namespaces are flat strings (no nesting)
2. A key is `namespace:original_key` (single colon
   separator)
3. The same NamespacedCache is safe to share across
   threads (the underlying SharedCache is
   thread-safe)
4. The same backing SharedCache can be wrapped by
   multiple NamespacedCache instances with different
   namespaces (no cross-talk)
5. Namespaces are URL-safe (lowercase + alphanumerics
   + hyphens + underscores)
6. Empty namespaces are rejected
"""
from __future__ import annotations

import logging
import re
from typing import Any, Protocol


logger = logging.getLogger(__name__)


# Allowed characters in a namespace name.
# Must start with a letter (to be Redis-safe) and
# contain only lowercase alphanumerics, hyphens, and
# underscores.
_NAMESPACE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


class InvalidNamespaceError(ValueError):
    """Raised when the namespace name is invalid."""

    def __init__(self, namespace: str) -> None:
        super().__init__(
            f"invalid namespace {namespace!r}: must match "
            f"{_NAMESPACE_RE.pattern}"
        )
        self.namespace = namespace


def validate_namespace(namespace: str) -> None:
    """Validate a namespace name. Raises
    InvalidNamespaceError if the name is invalid."""
    if not isinstance(namespace, str):
        raise InvalidNamespaceError(str(namespace))
    if not _NAMESPACE_RE.match(namespace):
        raise InvalidNamespaceError(namespace)


# ---------------------------------------------------------------------------
# Wrapped cache
# ---------------------------------------------------------------------------

class NamespacedCache:
    """A SharedCache that prefixes every key with a
    namespace. The wrapping is transparent to the
    caller."""

    def __init__(self, backend: Any, namespace: str) -> None:
        validate_namespace(namespace)
        self._backend = backend
        self._namespace = namespace

    @property
    def namespace(self) -> str:
        return self._namespace

    def _key(self, key: str) -> str:
        return f"{self._namespace}:{key}"

    def get(self, key: str) -> Any | None:
        return self._backend.get(self._key(key))

    def set(
        self, key: str, value: Any, ttl_seconds: int | None = None
    ) -> bool:
        return self._backend.set(
            self._key(key), value, ttl_seconds=ttl_seconds
        )

    def delete(self, key: str) -> bool:
        return self._backend.delete(self._key(key))

    def exists(self, key: str) -> bool:
        if hasattr(self._backend, "exists"):
            return self._backend.exists(self._key(key))
        return self.get(key) is not None

    def clear_namespace(self) -> int:
        """Drop all keys in this namespace. Returns the
        number of keys dropped."""
        if hasattr(self._backend, "delete_prefix"):
            return self._backend.delete_prefix(
                f"{self._namespace}:"
            )
        # Fallback: walk keys via .keys() if available
        if hasattr(self._backend, "keys"):
            keys = [
                k for k in self._backend.keys()
                if k.startswith(f"{self._namespace}:")
            ]
            for k in keys:
                self._backend.delete(k)
            return len(keys)
        logger.warning(
            "namespaced_cache_clear_namespace_unsupported: "
            "backend %s has no delete_prefix or keys",
            type(self._backend).__name__,
        )
        return 0

    def stats(self) -> dict[str, Any]:
        if hasattr(self._backend, "stats"):
            s = self._backend.stats()
            s["namespace"] = self._namespace
            return s
        return {"namespace": self._namespace, "backend": "unknown"}


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def namespaced_facts(
    backend: Any, user_id: str
) -> NamespacedCache:
    """Return a NamespacedCache for the fact store, with
    a per-user prefix."""
    return NamespacedCache(
        backend, namespace=f"facts-{user_id}"
    )


def namespaced_integrations(
    backend: Any, user_id: str
) -> NamespacedCache:
    """Return a NamespacedCache for the integration
    cache, with a per-user prefix."""
    return NamespacedCache(
        backend, namespace=f"integrations-{user_id}"
    )


def namespaced_refresh_log(backend: Any) -> NamespacedCache:
    """Return a NamespacedCache for the refresh log
    metadata cache (read-through)."""
    return NamespacedCache(backend, namespace="refresh-log-meta")
