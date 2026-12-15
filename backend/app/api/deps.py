from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import API_KEY_PREFIX, decode_access_token, hash_api_key
from app.db.session import get_db
from app.models.app import App, AppApiKey
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)


@dataclass(slots=True)
class AuthPrincipal:
    """Unified caller identity: either a Console User (JWT) or an APP (API Key)."""

    user: User | None = None
    app: App | None = None
    api_key: AppApiKey | None = None

    @property
    def is_app(self) -> bool:
        return self.app is not None


async def _authenticate_api_key(raw_key: str, db: AsyncSession) -> AuthPrincipal:
    cleaned = raw_key.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API Key",
        )

    key_hash = hash_api_key(cleaned)
    api_key_row = await db.scalar(
        select(AppApiKey)
        .options(selectinload(AppApiKey.app).selectinload(App.owner))
        .where(AppApiKey.key_hash == key_hash)
    )
    if api_key_row is None or not api_key_row.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked API Key",
        )

    now = datetime.now(UTC)
    if api_key_row.expires_at is not None:
        expires_at = api_key_row.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= now:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API Key has expired",
            )

    api_key_row.last_used_at = now
    await db.commit()
    return AuthPrincipal(app=api_key_row.app, api_key=api_key_row)


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials)
        sub = payload.get("sub")
        if not isinstance(sub, str):
            raise ValueError("Missing subject")
        user_id = UUID(sub)
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_auth_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    api_key: Annotated[str | None, Depends(api_key_scheme)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AuthPrincipal:
    """Authenticate either an APP via X-API-Key (or Bearer pdp_app_*) or a User via JWT."""
    if api_key is not None:
        return await _authenticate_api_key(api_key, db)

    if (
        credentials is not None
        and credentials.scheme.lower() == "bearer"
        and credentials.credentials.startswith(API_KEY_PREFIX)
    ):
        return await _authenticate_api_key(credentials.credentials, db)

    user = await get_current_user(credentials=credentials, db=db)
    return AuthPrincipal(user=user)


async def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="System administrator (Admin) privileges required",
        )
    return current_user


def ensure_owner_or_admin(current_user: User, owner_id: UUID, resource_label: str) -> None:
    if current_user.is_admin or owner_id == current_user.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=(
            f"You do not have permission to access this {resource_label.strip()} "
            "(only Admin or Owner can perform this operation)"
        ),
    )
