"""Auth service: password hashing, JWT tokens, refresh tokens.

Architecture:
- Password: bcrypt hash (via the `bcrypt` package, not passlib — passlib 1.7.4
  is incompatible with bcrypt >= 4.1)
- Access token: 1-day JWT, signed with HS256, contains {sub: user_id, exp}
- Refresh token: random 256-bit string, stored hashed in DB, 30-day lifetime
- Tokens sent in HttpOnly cookies: access_token (1 day), refresh_token (30 days)
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import structlog
from jose import JWTError, jwt

from app.core.config import get_settings

logger = structlog.get_logger(__name__)


# Bcrypt has a hard 72-byte limit on the password. Truncate defensively.
BCRYPT_MAX_PASSWORD_BYTES = 72


def _normalize_password(password: str) -> bytes:
    """Encode password to bytes and truncate to bcrypt's 72-byte limit.

    Bcrypt itself raises ValueError on passwords > 72 bytes. We truncate first
    so we never crash. The user shouldn't be using 72+ char passwords anyway
    (we enforce 8-128 chars in the API), but this is belt-and-suspenders.
    """
    return password.encode("utf-8")[:BCRYPT_MAX_PASSWORD_BYTES]


# ----- Password hashing -----

def hash_password(password: str) -> str:
    """Hash a password using bcrypt. Returns the hash suitable for DB storage."""
    pw_bytes = _normalize_password(password)
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(pw_bytes, salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against its bcrypt hash. Returns True if match."""
    if not password_hash:
        return False
    try:
        pw_bytes = _normalize_password(password)
        return bcrypt.checkpw(pw_bytes, password_hash.encode("utf-8"))
    except Exception as e:
        logger.warning("password_verify_failed", error=str(e))
        return False


# ----- JWT access tokens -----

def create_access_token(user_id: str, expires_delta: timedelta | None = None) -> str:
    """Create a signed JWT access token for the given user."""
    settings = get_settings()
    if expires_delta is None:
        expires_delta = timedelta(days=1)  # Solo-use: 1 day
    expire = datetime.now(timezone.utc) + expires_delta
    payload = {
        "sub": str(user_id),
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "type": "access",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any] | None:
    """Decode and verify a JWT access token. Returns the payload or None if invalid."""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if payload.get("type") != "access":
            return None
        return payload
    except JWTError as e:
        logger.debug("jwt_decode_failed", error=str(e))
        return None


# ----- Refresh tokens -----

def generate_refresh_token() -> tuple[str, str]:
    """Generate a refresh token. Returns (plaintext_token, hash_to_store)."""
    plaintext = secrets.token_urlsafe(32)  # ~256 bits of entropy
    token_hash = hashlib.sha256(plaintext.encode()).hexdigest()
    return plaintext, token_hash


def hash_refresh_token(plaintext: str) -> str:
    """Hash a refresh token for DB lookup."""
    return hashlib.sha256(plaintext.encode()).hexdigest()


def refresh_token_expiry() -> datetime:
    """Return the expiry datetime for a new refresh token (30 days from now)."""
    return datetime.now(timezone.utc) + timedelta(days=30)
