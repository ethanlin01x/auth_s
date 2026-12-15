import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import quote

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core import oidc
from app.core.config import Settings, get_settings
from app.core.security import create_access_token, verify_password
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    AuthProvidersResponse,
    GroupSummary,
    LoginRequest,
    TokenResponse,
    UserResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

SSO_STATE_COOKIE = "pdp_sso_state"
SSO_STATE_AUDIENCE = "pdp-sso-state"
SSO_STATE_TTL_MINUTES = 10
SSO_COOKIE_PATH = "/api/v1/auth/sso"


def _serialize_user(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        username=user.username,
        is_admin=user.is_admin,
        created_at=user.created_at,
        groups=[GroupSummary(id=group.id, name=group.name) for group in user.groups],
        sso_linked=user.sso_subject is not None,
        has_password=user.password_hash is not None,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    user = await db.scalar(
        select(User).options(selectinload(User.groups)).where(User.username == payload.username)
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
        )

    token = create_access_token(user_id=user.id, username=user.username)
    return TokenResponse(
        access_token=token,
        user=_serialize_user(user),
    )


@router.get("/me", response_model=UserResponse)
async def read_current_user(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserResponse:
    user = await db.scalar(
        select(User).options(selectinload(User.groups)).where(User.id == current_user.id)
    )
    assert user is not None
    return _serialize_user(user)


@router.get("/providers", response_model=AuthProvidersResponse)
async def list_auth_providers() -> AuthProvidersResponse:
    settings = get_settings()
    return AuthProvidersResponse(
        password=True,
        sso=oidc.is_configured(settings),
        sso_provider_name=settings.sso_provider_name,
    )


def _sso_error_redirect(settings: Settings, message: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{settings.frontend_url.rstrip('/')}/#sso_error={quote(message)}",
        status_code=status.HTTP_302_FOUND,
    )
    response.delete_cookie(SSO_STATE_COOKIE, path=SSO_COOKIE_PATH)
    return response


@router.get("/sso/login")
async def sso_login() -> RedirectResponse:
    settings = get_settings()
    if not oidc.is_configured(settings):
        return _sso_error_redirect(settings, "SSO is not enabled")

    try:
        metadata = await oidc.get_provider_metadata(settings)
    except oidc.OIDCError as exc:
        logger.warning("SSO login failed: %s", exc)
        return _sso_error_redirect(settings, "Cannot reach the SSO identity provider")

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    code_verifier, code_challenge = oidc.new_pkce_pair()
    state_cookie = jwt.encode(
        {
            "aud": SSO_STATE_AUDIENCE,
            "state": state,
            "nonce": nonce,
            "code_verifier": code_verifier,
            "exp": datetime.now(UTC) + timedelta(minutes=SSO_STATE_TTL_MINUTES),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    response = RedirectResponse(
        oidc.build_authorization_url(settings, metadata, state, nonce, code_challenge),
        status_code=status.HTTP_302_FOUND,
    )
    response.set_cookie(
        SSO_STATE_COOKIE,
        state_cookie,
        max_age=SSO_STATE_TTL_MINUTES * 60,
        path=SSO_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=settings.oidc_redirect_uri.startswith("https://"),
    )
    return response


def _username_from_claims(settings: Settings, claims: dict[str, Any]) -> str | None:
    for claim in (settings.oidc_username_claim, "email", "sub"):
        value = claims.get(claim)
        if isinstance(value, str) and value.strip():
            return "_".join(value.split())[:64]
    return None


async def _resolve_sso_user(
    db: AsyncSession,
    settings: Settings,
    claims: dict[str, Any],
) -> User:
    """Find the user linked to this SSO identity, linking or creating one on first login."""
    sso_subject = f"{claims['iss']}|{claims['sub']}"[:255]
    user = await db.scalar(select(User).where(User.sso_subject == sso_subject))
    if user is not None:
        return user

    username = _username_from_claims(settings, claims)
    if username is None:
        raise oidc.OIDCError("ID token does not contain a usable username")

    user = await db.scalar(select(User).where(User.username == username))
    if user is not None:
        if user.sso_subject is not None:
            raise oidc.OIDCError(
                f"Account '{username}' is already linked to a different SSO identity"
            )
        user.sso_subject = sso_subject
        logger.info("Linked SSO identity to existing user %s", username)
    else:
        user = User(username=username, password_hash=None, sso_subject=sso_subject)
        db.add(user)
        logger.info("Created user %s on first SSO login", username)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise oidc.OIDCError(f"Could not provision account '{username}'") from exc
    await db.refresh(user)
    return user


@router.get("/sso/callback")
async def sso_callback(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    if not oidc.is_configured(settings):
        return _sso_error_redirect(settings, "SSO is not enabled")
    if error:
        return _sso_error_redirect(
            settings, f"SSO sign-in was rejected: {error_description or error}"
        )

    raw_state = request.cookies.get(SSO_STATE_COOKIE)
    if not code or not state or not raw_state:
        return _sso_error_redirect(settings, "SSO session expired, please try again")
    try:
        saved = jwt.decode(
            raw_state,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            audience=SSO_STATE_AUDIENCE,
        )
    except jwt.PyJWTError:
        return _sso_error_redirect(settings, "SSO session expired, please try again")
    if not secrets.compare_digest(str(saved.get("state", "")), state):
        return _sso_error_redirect(settings, "SSO state mismatch, please try again")

    try:
        metadata = await oidc.get_provider_metadata(settings)
        claims = await oidc.exchange_code_for_claims(
            settings, metadata, code, str(saved["code_verifier"]), str(saved["nonce"])
        )
        user = await _resolve_sso_user(db, settings, claims)
    except oidc.OIDCError as exc:
        logger.warning("SSO callback failed: %s", exc)
        return _sso_error_redirect(settings, str(exc))

    token = create_access_token(user_id=user.id, username=user.username)
    response = RedirectResponse(
        f"{settings.frontend_url.rstrip('/')}/#sso_token={quote(token)}",
        status_code=status.HTTP_302_FOUND,
    )
    response.delete_cookie(SSO_STATE_COOKIE, path=SSO_COOKIE_PATH)
    return response
