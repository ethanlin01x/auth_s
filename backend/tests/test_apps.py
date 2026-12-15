from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.base import Base
from app.db.seed import seed_default_user
from app.db.session import get_db
from app.main import app


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as seed_session:
        await seed_default_user(seed_session, get_settings())

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.state.spicedb = None

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as async_client:
            yield async_client
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


async def test_apps_require_authentication(client: AsyncClient) -> None:
    res = await client.get("/api/v1/apps")
    assert res.status_code == 401


async def test_app_crud_and_owner_protection(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Create another user to assign as owner
    alice_res = await client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "secret123"},
        headers=headers,
    )
    assert alice_res.status_code == 201
    alice = alice_res.json()

    # Creating APP with unknown owner fails with 404
    missing_owner = await client.post(
        "/api/v1/apps",
        json={"name": "ghost-app", "owner_id": str(uuid4())},
        headers=headers,
    )
    assert missing_owner.status_code == 404

    # Create APP owned by alice
    create_res = await client.post(
        "/api/v1/apps",
        json={"name": "analytics-bi", "owner_id": alice["id"]},
        headers=headers,
    )
    assert create_res.status_code == 201
    created_app = create_res.json()
    assert created_app["name"] == "analytics-bi"
    assert created_app["owner_id"] == alice["id"]
    assert created_app["owner_username"] == "alice"

    # Duplicate APP name fails with 409
    dup_res = await client.post(
        "/api/v1/apps",
        json={"name": "analytics-bi", "owner_id": alice["id"]},
        headers=headers,
    )
    assert dup_res.status_code == 409

    # Create APP with default owner (current logged-in user)
    default_owner_res = await client.post(
        "/api/v1/apps",
        json={"name": "data-catalog"},
        headers=headers,
    )
    assert default_owner_res.status_code == 201
    assert default_owner_res.json()["owner_username"] == settings.default_admin_username

    # List returns both APPs
    list_res = await client.get("/api/v1/apps", headers=headers)
    assert list_res.status_code == 200
    assert [item["name"] for item in list_res.json()] == ["analytics-bi", "data-catalog"]

    # Deleting alice while she owns an APP fails with 409
    delete_owner_blocked = await client.delete(f"/api/v1/users/{alice['id']}", headers=headers)
    assert delete_owner_blocked.status_code == 409

    # Delete alice's APP succeeds
    delete_app_res = await client.delete(f"/api/v1/apps/{created_app['id']}", headers=headers)
    assert delete_app_res.status_code == 204

    # Deleting non-existent APP returns 404
    delete_again = await client.delete(f"/api/v1/apps/{created_app['id']}", headers=headers)
    assert delete_again.status_code == 404

    # Now deleting alice succeeds
    delete_alice_ok = await client.delete(f"/api/v1/users/{alice['id']}", headers=headers)
    assert delete_alice_ok.status_code == 204
