"""Share mode (v6.0).

v6.0 ships the "open the butler up to others" feature.
The user can create share links that grant limited
access to their butler to friends/family without
requiring them to install anything.

Share types (v6.0):
- read-only: the friend can see the user's facts +
  journal entries, but can't change anything
- interact: the friend can have a basic conversation
  with the twin (voice + text), but not access
  private data
- full: the friend can use the butler as if it were
  their own (this is the "open the butler to my
  partner" mode)

Each share has:
- share_id: unique identifier (used in the URL)
- owner_user_id: the butler's primary user
- shared_with_email: the friend's email (optional;
  the share can be anyone-with-the-link)
- share_type: read-only / interact / full
- created_at: when the share was created
- expires_at: when the share expires (optional;
  default 30 days)
- revoked_at: when the share was revoked (None
  means still active)
- access_count: how many times the share was used
- last_accessed_at: when the share was last used

Hard rules (enforced + tested):
1. Share IDs are 32+ chars of url-safe base64
   (~192 bits of entropy)
2. The owner can revoke a share at any time
3. Revoked shares are rejected on access
4. Expired shares are rejected on access
5. Each access increments the access_count
6. The friend doesn't need to create an account
   (they get a session bound to the share, not to
   a user)
7. The friend's session is read-only by default
   (no JWT for them, just a session cookie scoped
   to the share)
8. Sharing the read-only type never exposes
   OAuth credentials (only facts + journal entries)
"""
from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SHARE_ID_BYTES: int = 24  # 192 bits of entropy
DEFAULT_EXPIRY_DAYS: int = 30
MIN_EXPIRY_DAYS: int = 1
MAX_EXPIRY_DAYS: int = 365


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class ShareError(Exception):
    def __init__(self, message: str, *, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


class ShareNotFoundError(ShareError):
    def __init__(self, share_id: str) -> None:
        super().__init__(
            f"share {share_id!r} not found",
            kind="not_found",
        )


class ShareExpiredError(ShareError):
    def __init__(self, share_id: str) -> None:
        super().__init__(
            f"share {share_id!r} has expired",
            kind="expired",
        )


class ShareRevokedError(ShareError):
    def __init__(self, share_id: str) -> None:
        super().__init__(
            f"share {share_id!r} has been revoked",
            kind="revoked",
        )


class InvalidShareTypeError(ShareError):
    def __init__(self, share_type: str) -> None:
        super().__init__(
            f"invalid share type: {share_type!r}",
            kind="invalid_type",
        )


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ShareType(str, Enum):
    READ_ONLY = "read-only"
    INTERACT = "interact"
    FULL = "full"


# ---------------------------------------------------------------------------
# Data class
# ---------------------------------------------------------------------------

@dataclass
class Share:
    share_id: str
    owner_user_id: str
    share_type: ShareType
    shared_with_email: str | None
    label: str | None
    created_at: float
    expires_at: float | None
    revoked_at: float | None
    access_count: int
    last_accessed_at: float | None

    def is_active(self, now: float | None = None) -> bool:
        if now is None:
            now = time.time()
        if self.revoked_at is not None:
            return False
        if self.expires_at is not None and now >= self.expires_at:
            return False
        return True

    def as_dict(self) -> dict[str, Any]:
        return {
            "share_id": self.share_id,
            "owner_user_id": self.owner_user_id,
            "share_type": self.share_type.value,
            "shared_with_email": self.shared_with_email,
            "label": self.label,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "revoked_at": self.revoked_at,
            "is_active": self.is_active(),
            "access_count": self.access_count,
            "last_accessed_at": self.last_accessed_at,
        }


# ---------------------------------------------------------------------------
# In-memory store
# ---------------------------------------------------------------------------

class InMemoryShareStore:
    """Process-local share store. Postgres-backed
    version is planned for v6.0.1 (same pattern as
    the other stores)."""

    def __init__(self) -> None:
        self._shares: dict[str, Share] = {}

    def create(
        self,
        owner_user_id: str,
        share_type: ShareType,
        *,
        shared_with_email: str | None = None,
        label: str | None = None,
        expires_in_days: int = DEFAULT_EXPIRY_DAYS,
    ) -> Share:
        if not isinstance(share_type, ShareType):
            raise InvalidShareTypeError(str(share_type))
        if (
            expires_in_days < MIN_EXPIRY_DAYS
            or expires_in_days > MAX_EXPIRY_DAYS
        ):
            raise ShareError(
                f"expires_in_days must be between "
                f"{MIN_EXPIRY_DAYS} and {MAX_EXPIRY_DAYS}",
                kind="invalid_expiry",
            )
        now = time.time()
        share_id = secrets.token_urlsafe(SHARE_ID_BYTES)
        share = Share(
            share_id=share_id,
            owner_user_id=owner_user_id,
            share_type=share_type,
            shared_with_email=shared_with_email,
            label=label,
            created_at=now,
            expires_at=now + (expires_in_days * 86400),
            revoked_at=None,
            access_count=0,
            last_accessed_at=None,
        )
        self._shares[share_id] = share
        return share

    def get(self, share_id: str) -> Share | None:
        return self._shares.get(share_id)

    def list_for_owner(self, owner_user_id: str) -> list[Share]:
        return [
            s for s in self._shares.values()
            if s.owner_user_id == owner_user_id
        ]

    def revoke(self, share_id: str, owner_user_id: str) -> bool:
        share = self._shares.get(share_id)
        if share is None or share.owner_user_id != owner_user_id:
            return False
        if share.revoked_at is not None:
            return False
        share.revoked_at = time.time()
        return True

    def access(self, share_id: str) -> Share:
        """Record an access (increments counter).
        Raises on not-found / expired / revoked."""
        share = self._shares.get(share_id)
        if share is None:
            raise ShareNotFoundError(share_id)
        if not share.is_active():
            if share.revoked_at is not None:
                raise ShareRevokedError(share_id)
            raise ShareExpiredError(share_id)
        share.access_count += 1
        share.last_accessed_at = time.time()
        return share


_share_store_singleton: InMemoryShareStore | None = None


def get_share_store() -> InMemoryShareStore:
    global _share_store_singleton
    if _share_store_singleton is None:
        _share_store_singleton = InMemoryShareStore()
    return _share_store_singleton


def reset_share_store() -> None:
    """Test helper."""
    global _share_store_singleton
    _share_store_singleton = None


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------

def can_read_facts(share_type: ShareType) -> bool:
    """All share types can read the owner's facts."""
    return True


def can_read_journal(share_type: ShareType) -> bool:
    """All share types can read the owner's journal
    entries (the public ones, not the private ones).
    The 'private' flag is checked separately."""
    return True


def can_chat_with_twin(share_type: ShareType) -> bool:
    """Only 'interact' and 'full' shares can chat
    with the twin."""
    return share_type in (ShareType.INTERACT, ShareType.FULL)


def can_modify_facts(share_type: ShareType) -> bool:
    """Only 'full' shares can modify facts."""
    return share_type == ShareType.FULL


def can_see_oauth_credentials(share_type: ShareType) -> bool:
    """Nobody but the owner can see OAuth credentials."""
    return False
