import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.apps import router as apps_router
from app.api.auth import router as auth_router
from app.api.data import router as data_router
from app.api.groups import router as groups_router
from app.api.health import router as health_router
from app.api.pdp import router as pdp_router
from app.api.users import router as users_router
from app.core.config import get_settings
from app.db.global_actions import sync_global_data_actions
from app.db.seed import seed_default_user
from app.db.session import async_session_factory, engine
from app.spicedb.client import create_spicedb_client

settings = get_settings()


def _configure_app_logging() -> None:
    """Emit INFO logs from this application's own loggers (app.*), including app.audit."""
    app_logger = logging.getLogger("app")
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)


_configure_app_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.spicedb = create_spicedb_client(settings)
    async with async_session_factory() as session:
        await seed_default_user(session, settings)
        await sync_global_data_actions(session, app.state.spicedb)
    yield
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(groups_router, prefix="/api/v1")
app.include_router(apps_router, prefix="/api/v1")
app.include_router(data_router, prefix="/api/v1")
app.include_router(pdp_router, prefix="/api/v1")


@app.get("/")
async def root() -> dict[str, str]:
    return {"service": settings.app_name, "env": settings.app_env, "docs": "/docs"}
