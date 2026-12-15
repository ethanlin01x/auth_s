import logging

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.models.user import User

logger = logging.getLogger(__name__)


async def seed_default_user(session: AsyncSession, settings: Settings | None = None) -> User | None:
    """Create the initial bootstrap account if no users exist yet."""
    cfg = settings or get_settings()
    try:
        count = await session.scalar(select(func.count()).select_from(User))
        if count and count > 0:
            return None

        user = User(
            username=cfg.default_admin_username,
            password_hash=hash_password(cfg.default_admin_password),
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
