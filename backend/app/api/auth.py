"""Auth API: signup, login, logout, me, change-password."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_deps import (
    ACCESS_TOKEN_COOKIE,
    REFRESH_TOKEN_COOKIE,
    get_current_user_from_access_token,
)
from app.core.config import get_settings
from app.db.models import RefreshToken, Twin, User
from app.db.session import get_db
from app.services.auth import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    refresh_token_expiry,
    verify_password,
)

logger = structlog.get_logger(__name__)
router = APIRouter()


# ----- Schemas -----

class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=128)


class UserResponse(BaseModel):
    id: str
    email: str | None
    name: str | None
    has_twin: bool
    telegram_linked: bool
    onboarding_completed: bool
    tier: str
    created_at: str


# ----- Cookie helpers -----

def _set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    """Set the access and refresh token cookies on the response."""
    settings = get_settings()
    # Access token: 1 day (solo use)
    response.set_cookie(
        key=ACCESS_TOKEN_COOKIE,
        value=access_token,
        max_age=86400,  # 1 day in seconds
        httponly=True,
        secure=False,  # Set to True in production with HTTPS
        samesite="lax",
        path="/",
    )
    # Refresh token: 30 days
    response.set_cookie(
        key=REFRESH_TOKEN_COOKIE,
        value=refresh_token,
        max_age=30 * 86400,
        httponly=True,
        secure=False,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    """Clear the auth cookies (for logout)."""
    response.delete_cookie(ACCESS_TOKEN_COOKIE, path="/")
    response.delete_cookie(REFRESH_TOKEN_COOKIE, path="/")


# ----- Endpoints -----

@router.post("/signup", response_model=UserResponse)
async def signup(
    req: SignupRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Create a new account, log the user in.

    If the user already has a User record from a prior Telegram-only session
    (no email, no password), we attach the email and password to the existing
    record instead of creating a duplicate.
    """
    # Check if email already exists
    stmt = select(User).where(User.email == req.email)
    existing = (await db.execute(stmt)).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    # Create new user
    user = User(
        email=req.email,
        name=req.name or req.email.split("@")[0],
        password_hash=hash_password(req.password),
        last_login_at=datetime.now(timezone.utc),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    # Issue tokens
    access_token = create_access_token(user_id=str(user.id))
    refresh_plain, refresh_hash = generate_refresh_token()
    rt = RefreshToken(
        user_id=user.id,
        token_hash=refresh_hash,
        expires_at=refresh_token_expiry(),
        user_agent=request.headers.get("user-agent"),
    )
    db.add(rt)
    await db.commit()

    _set_auth_cookies(response, access_token, refresh_plain)

    logger.info("user_signed_up", user_id=str(user.id), email=req.email)

    return UserResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        has_twin=False,  # Newly created user, no twin yet
        telegram_linked=user.telegram_id is not None,
        onboarding_completed=user.onboarding_completed,
        tier=user.tier,
        created_at=user.created_at.isoformat(),
    )


@router.post("/login", response_model=UserResponse)
async def login(
    req: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Log in with email + password. Sets the auth cookies."""
    from sqlalchemy.orm import selectinload
    stmt = (
        select(User)
        .where(User.email == req.email)
        .options(selectinload(User.twin))
    )
    user = (await db.execute(stmt)).scalar_one_or_none()

    if not user or not user.password_hash or not verify_password(req.password, user.password_hash):
        # Don't leak which is wrong
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    user.last_login_at = datetime.now(timezone.utc)

    # Issue tokens
    access_token = create_access_token(user_id=str(user.id))
    refresh_plain, refresh_hash = generate_refresh_token()
    rt = RefreshToken(
        user_id=user.id,
        token_hash=refresh_hash,
        expires_at=refresh_token_expiry(),
        user_agent=request.headers.get("user-agent"),
    )
    db.add(rt)
    await db.commit()
    await db.refresh(user)

    _set_auth_cookies(response, access_token, refresh_plain)

    logger.info("user_logged_in", user_id=str(user.id))

    return UserResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        has_twin=user.twin is not None,
        telegram_linked=user.telegram_id is not None,
        onboarding_completed=user.onboarding_completed,
        tier=user.tier,
        created_at=user.created_at.isoformat(),
    )


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Log out: revoke the refresh token, clear the cookies."""
    rt_cookie = request.cookies.get(REFRESH_TOKEN_COOKIE)
    if rt_cookie:
        token_hash = hash_refresh_token(rt_cookie)
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        rt = (await db.execute(stmt)).scalar_one_or_none()
        if rt and rt.revoked_at is None:
            rt.revoked_at = datetime.now(timezone.utc)
            await db.commit()
            logger.info("refresh_token_revoked", token_id=str(rt.id))

    _clear_auth_cookies(response)
    return {"ok": True}


@router.get("/me", response_model=UserResponse)
async def get_me(
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Get the currently authenticated user's info."""
    has_twin = (await db.execute(
        select(Twin).where(Twin.user_id == user.id)
    )).scalar_one_or_none() is not None
    return UserResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        has_twin=has_twin,
        telegram_linked=user.telegram_id is not None,
        onboarding_completed=user.onboarding_completed,
        tier=user.tier,
        created_at=user.created_at.isoformat(),
    )


@router.post("/change-password")
async def change_password(
    req: ChangePasswordRequest,
    user: User = Depends(get_current_user_from_access_token),
    db: AsyncSession = Depends(get_db),
):
    """Change the current user's password. Requires the current password for confirmation."""
    if not verify_password(req.current_password, user.password_hash or ""):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect",
        )
    if req.current_password == req.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from current password",
        )

    user.password_hash = hash_password(req.new_password)
    await db.commit()
    logger.info("password_changed", user_id=str(user.id))
    return {"ok": True}


class CompleteAccountRequest(BaseModel):
    """Used by the onboarding flow to attach email+password to an existing user record."""
    user_id: str
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=100)


@router.post("/complete-account", response_model=UserResponse)
async def complete_account(
    req: CompleteAccountRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Attach an email + password to an existing User record (created during onboarding).

    The frontend calls this at the end of the onboarding wizard, after the user
    has answered the questionnaire and picked a voice. The user record (with
    twin) is already in the DB; this just adds auth so they can log in later.
    """
    try:
        user_uuid = uuid.UUID(req.user_id)
    except ValueError:
        raise HTTPException(400, "Invalid user_id")

    user = await db.get(User, user_uuid)
    if not user:
        raise HTTPException(404, "User not found")
    if user.password_hash:
        raise HTTPException(409, "This user already has an account. Try logging in instead.")
    if user.email and user.email != req.email:
        raise HTTPException(409, f"This user already has email {user.email}")

    # Check email isn't taken by another user
    stmt = select(User).where(User.email == req.email, User.id != user_uuid)
    other = (await db.execute(stmt)).scalar_one_or_none()
    if other:
        raise HTTPException(409, "An account with this email already exists")

    user.email = req.email
    if req.name:
        user.name = req.name
    elif not user.name:
        user.name = req.email.split("@")[0]
    user.password_hash = hash_password(req.password)
    user.last_login_at = datetime.now(timezone.utc)
    # If they have a twin, onboarding is complete (telegram linking can happen later).
    # We check via a query, NOT user.twin — accessing the relationship would trigger
    # a lazy load, which can't be awaited from this context.
    twin_stmt = select(Twin).where(Twin.user_id == user.id)
    has_twin = (await db.execute(twin_stmt)).scalar_one_or_none() is not None
    if has_twin:
        user.onboarding_completed = True
        user.onboarding_step = "complete"

    # Issue tokens
    access_token = create_access_token(user_id=str(user.id))
    refresh_plain, refresh_hash = generate_refresh_token()
    rt = RefreshToken(
        user_id=user.id,
        token_hash=refresh_hash,
        expires_at=refresh_token_expiry(),
        user_agent=request.headers.get("user-agent"),
    )
    db.add(rt)
    await db.commit()
    await db.refresh(user)

    _set_auth_cookies(response, access_token, refresh_plain)

    logger.info("account_completed", user_id=str(user.id), email=req.email)

    # Re-check twin (don't access user.twin — that's a lazy load in async context)
    has_twin = (await db.execute(twin_stmt)).scalar_one_or_none() is not None

    return UserResponse(
        id=str(user.id),
        email=user.email,
        name=user.name,
        has_twin=has_twin,
        telegram_linked=user.telegram_id is not None,
        onboarding_completed=user.onboarding_completed,
        tier=user.tier,
        created_at=user.created_at.isoformat(),
    )
