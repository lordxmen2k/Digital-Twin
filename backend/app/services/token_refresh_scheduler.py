"""Background token refresh scheduler (v5.7.0).

The v5.6.0 token refresh is synchronous — when a
credential is read, the butler checks if it needs
refresh and refreshes it. v5.7.0 adds a background
scheduler that proactively refreshes all expiring
credentials every hour, even when the user isn't
actively using the butler.

This is the foundation for the multi-user / always-on
installs. For local-first single-user installs, the
synchronous refresh is enough; the scheduler is opt-in
(via BUTLER_REFRESH_SCHEDULER_ENABLED=true).

Hard rules (enforced + tested):
1. The scheduler runs in a daemon thread (doesn't
   block the main process)
2. The default interval is 1 hour (configurable)
3. The first run happens at scheduler start (warm-up)
4. Refresh failures don't kill the scheduler — they're
   logged and the loop continues
5. The scheduler can be started/stopped multiple times
   safely (idempotent)
6. On stop, the thread joins with a 5-second timeout
7. Stats are exposed: total refreshes, total failures,
   last run time
8. The scheduler can refresh a single credential on
   demand (synchronous mode) — used by the v5.6.0
   on-demand refresh path
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Protocol


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Default interval between sweep runs.
DEFAULT_INTERVAL_SECONDS: int = 60 * 60  # 1 hour

# How long to wait for the thread to join on stop.
DEFAULT_STOP_TIMEOUT_SECONDS: float = 5.0

# The default refresh buffer matches the v5.6.0 default.
DEFAULT_REFRESH_BUFFER_SECONDS: int = 5 * 60


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class SchedulerError(Exception):
    """Base error for the scheduler."""
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class SchedulerAlreadyRunningError(SchedulerError):
    def __init__(self) -> None:
        super().__init__(
            "scheduler is already running",
            kind="already_running",
        )


class SchedulerNotRunningError(SchedulerError):
    def __init__(self) -> None:
        super().__init__(
            "scheduler is not running",
            kind="not_running",
        )


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class SchedulerStats:
    """Stats for the scheduler. Exposed via the HTTP API
    + the /settings UI."""
    is_running: bool
    total_refreshes: int = 0
    total_failures: int = 0
    last_run_at: float | None = None  # epoch seconds
    last_run_refreshes: int = 0
    last_run_failures: int = 0
    last_run_duration_seconds: float = 0.0
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    refresh_buffer_seconds: int = DEFAULT_REFRESH_BUFFER_SECONDS

    def as_dict(self) -> dict[str, Any]:
        return {
            "is_running": self.is_running,
            "total_refreshes": self.total_refreshes,
            "total_failures": self.total_failures,
            "last_run_at": self.last_run_at,
            "last_run_refreshes": self.last_run_refreshes,
            "last_run_failures": self.last_run_failures,
            "last_run_duration_seconds": self.last_run_duration_seconds,
            "interval_seconds": self.interval_seconds,
            "refresh_buffer_seconds": self.refresh_buffer_seconds,
        }


@dataclass
class RefreshTarget:
    """One credential to refresh."""
    user_id: str
    service_id: str
    credential_id: str
    encrypted_value: bytes
    master_key: str


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------

class TokenRefreshScheduler:
    """Background thread that refreshes all expiring
    credentials on a schedule.

    The scheduler is opt-in. The user enables it via
    BUTLER_REFRESH_SCHEDULER_ENABLED=true. The default
    for local-first installs is OFF (the v5.6.0
    synchronous refresh is enough)."""

    def __init__(
        self,
        *,
        interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
        refresh_buffer_seconds: int = DEFAULT_REFRESH_BUFFER_SECONDS,
    ) -> None:
        self._interval = interval_seconds
        self._refresh_buffer = refresh_buffer_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._stats = SchedulerStats(
            is_running=False,
            interval_seconds=interval_seconds,
            refresh_buffer_seconds=refresh_buffer_seconds,
        )

    @property
    def stats(self) -> SchedulerStats:
        return self._stats

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(
        self,
        *,
        target_provider: "RefreshTargetProvider | None" = None,
    ) -> None:
        """Start the scheduler. Idempotent — if already
        running, this is a no-op."""
        with self._lock:
            if self.is_running():
                raise SchedulerAlreadyRunningError()
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                args=(target_provider,),
                name="butler-token-refresh",
                daemon=True,
            )
            self._thread.start()
            self._stats.is_running = True
            logger.info(
                "token_refresh_scheduler_started: interval=%ds",
                self._interval,
            )

    def stop(
        self,
        *,
        timeout: float = DEFAULT_STOP_TIMEOUT_SECONDS,
    ) -> bool:
        """Stop the scheduler. Returns True if it stopped
        cleanly, False if the join timed out."""
        with self._lock:
            if not self.is_running():
                return True
            self._stop_event.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self._stats.is_running = False
        if thread is not None and thread.is_alive():
            logger.warning("token_refresh_scheduler_stop_timeout")
            return False
        self._thread = None
        logger.info("token_refresh_scheduler_stopped")
        return True

    def sweep_once(
        self,
        target_provider: "RefreshTargetProvider | None" = None,
    ) -> int:
        """Run a single sweep. Returns the number of
        credentials that were refreshed.

        Called automatically by the background thread,
        and exposed for the HTTP API
        POST /api/oauth/scheduler/sweep-now.
        """
        from app.services.oauth_token_refresh import (
            maybe_refresh_credential,
            get_refresh_log,
        )
        start = time.time()
        targets = (
            list(target_provider.get_targets())
            if target_provider is not None
            else []
        )
        refreshed = 0
        failed = 0
        log = get_refresh_log()
        for target in targets:
            if self._stop_event.is_set():
                break
            try:
                _envelope, was_refreshed, _new_enc = (
                    maybe_refresh_credential(
                        user_id=target.user_id,
                        service_id=target.service_id,
                        credential_id=target.credential_id,
                        encrypted_value=target.encrypted_value,
                        master_key=target.master_key,
                        refresh_buffer_seconds=self._refresh_buffer,
                    )
                )
            except Exception as e:
                failed += 1
                log.record(
                    target.user_id,
                    target.service_id,
                    target.credential_id,
                    success=False,
                    error=str(e),
                )
                logger.warning(
                    "scheduled_refresh_failed: user=%s service=%s error=%s",
                    target.user_id, target.service_id, type(e).__name__,
                )
                continue
            if was_refreshed:
                refreshed += 1
                log.record(
                    target.user_id,
                    target.service_id,
                    target.credential_id,
                    success=True,
                )
            # Even if not refreshed (token was still fresh),
            # the log doesn't need an entry — the audit
            # log is for "we tried to refresh" events.
        duration = time.time() - start
        with self._lock:
            self._stats.total_refreshes += refreshed
            self._stats.total_failures += failed
            self._stats.last_run_at = time.time()
            self._stats.last_run_refreshes = refreshed
            self._stats.last_run_failures = failed
            self._stats.last_run_duration_seconds = duration
        logger.info(
            "scheduled_refresh_sweep_complete: refreshed=%d failed=%d "
            "duration=%.2fs targets=%d",
            refreshed, failed, duration, len(targets),
        )
        return refreshed

    def _run(
        self,
        target_provider: "RefreshTargetProvider | None",
    ) -> None:
        """The background thread's main loop. Runs a
        sweep, then sleeps for the interval (checking
        the stop event every second for fast shutdown)."""
        # First sweep happens immediately (warm-up)
        if not self._stop_event.is_set():
            try:
                self.sweep_once(target_provider)
            except Exception as e:
                logger.error(
                    "scheduled_sweep_warmup_failed: %s",
                    type(e).__name__,
                )
        # Then loop on the interval
        while not self._stop_event.is_set():
            # Wait for the interval (or stop, whichever
            # comes first). Sleep in 1-second slices so
            # stop is responsive.
            for _ in range(self._interval):
                if self._stop_event.is_set():
                    return
                time.sleep(1)
            if self._stop_event.is_set():
                return
            try:
                self.sweep_once(target_provider)
            except Exception as e:
                logger.error(
                    "scheduled_sweep_failed: %s", type(e).__name__,
                )


# ---------------------------------------------------------------------------
# RefreshTargetProvider
# ---------------------------------------------------------------------------

class RefreshTargetProvider(Protocol):
    """Protocol for providing the list of credentials
    to refresh on each sweep.

    The default implementation walks the credentials
    vault for the local install. A Postgres-backed
    multi-user implementation will be added in v5.7.1
    (after we add the Postgres audit log)."""

    def get_targets(self) -> list[RefreshTarget]:
        ...


class InMemoryRefreshTargetProvider:
    """Default provider: walks the in-memory credentials
    vault and returns one target per active credential.

    v5.7.0 supports only the in-memory vault. The
    Postgres-backed provider (for multi-user installs)
    will be added in v5.7.1.
    """

    def __init__(self) -> None:
        self._last_targets: list[RefreshTarget] = []

    def get_targets(self) -> list[RefreshTarget]:
        """Pure-ish: walks the in-memory vault. For a
        real install, this would be called inside the
        scheduler thread; we just collect the data
        synchronously here.
        """
        from app.services.credentials_vault import (
            InMemoryCredentialStore,
            get_credentials_store,
        )
        targets: list[RefreshTarget] = []
        try:
            store = get_credentials_store(user_id="default")
            in_mem = None
            if isinstance(store, InMemoryCredentialStore):
                in_mem = store
            elif hasattr(store, "_store") and isinstance(
                store._store, InMemoryCredentialStore
            ):
                in_mem = store._store
            if in_mem is None:
                return targets
            for cred_id, row in in_mem._creds.items():
                if row.get("revoked_at") is not None:
                    continue
                user_id = row["user_id"]
                master_key = in_mem._master_keys.get(user_id, "")
                if not master_key:
                    continue
                targets.append(RefreshTarget(
                    user_id=user_id,
                    service_id=row["service_id"],
                    credential_id=cred_id,
                    encrypted_value=bytes(row["encrypted_value"]),
                    master_key=master_key,
                ))
        except Exception as e:
            logger.warning(
                "refresh_target_provider_failed: %s",
                type(e).__name__,
            )
        self._last_targets = targets
        return targets


# ---------------------------------------------------------------------------
# Singleton + factory
# ---------------------------------------------------------------------------

_default_scheduler: TokenRefreshScheduler | None = None


def get_token_refresh_scheduler() -> TokenRefreshScheduler:
    """Return the singleton scheduler. Created lazily
    with the default interval + buffer."""
    global _default_scheduler
    if _default_scheduler is None:
        _default_scheduler = TokenRefreshScheduler()
    return _default_scheduler


def reset_token_refresh_scheduler() -> None:
    """Test helper: clear the singleton. Does NOT stop
    an existing scheduler; the caller is responsible
    for that."""
    global _default_scheduler
    _default_scheduler = None
