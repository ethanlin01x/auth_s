import logging

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.models.data import GlobalDataAction
from app.models.user import User
from app.schemas.data import DEFAULT_SOURCE_ACTIONS

logger = logging.getLogger(__name__)


async def seed_default_global_data_actions(session: AsyncSession) -> list[GlobalDataAction]:
    """Seed baseline system-wide data actions if the table is empty."""
    try:
        count = await session.scalar(select(func.count()).select_from(GlobalDataAction))
        if count and count > 0:
            return []

        created = [GlobalDataAction(name=name) for name in DEFAULT_SOURCE_ACTIONS]
        session.add_all(created)
        await session.commit()
        logger.info("Seeded default global data actions: %s", list(DEFAULT_SOURCE_ACTIONS))
        return created
    except (SQLAlchemyError, OSError) as exc:
        await session.rollback()
        logger.warning("Skipping global data actions seed: %s", exc)
        return []


async def seed_default_user(session: AsyncSession, settings: Settings | None = None) -> User | None:
    """Create the initial bootstrap account if no users exist yet."""
    cfg = settings or get_settings()
    if not cfg.default_admin_username or not cfg.default_admin_password:
        logger.warning(
            "DEFAULT_ADMIN_USERNAME / DEFAULT_ADMIN_PASSWORD not set; skipping bootstrap admin"
        )
        return None
    try:
        count = await session.scalar(select(func.count()).select_from(User))
        if count and count > 0:
            return None

        user = User(
            username=cfg.default_admin_username,
            password_hash=hash_password(cfg.default_admin_password),
            is_admin=True,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        logger.info("Seeded default bootstrap user: %s", user.username)
        return user
    except (SQLAlchemyError, OSError) as exc:
        await session.rollback()
        logger.warning("Skipping default user seed (database may not be ready yet): %s", exc)
        return None
