from collections.abc import AsyncGenerator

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


async def test_unauthenticated_requests_are_rejected(client: AsyncClient) -> None:
    me_res = await client.get("/api/v1/auth/me")
    assert me_res.status_code == 401

    users_res = await client.get("/api/v1/users")
    assert users_res.status_code == 401


async def test_login_and_user_crud_flow(client: AsyncClient) -> None:
    settings = get_settings()

    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.default_admin_username, "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    assert login_res.status_code == 200
    token_data = login_res.json()
    token = token_data["access_token"]
    admin_id = token_data["user"]["id"]
    headers = {"Authorization": f"Bearer {token}"}

    me_res = await client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["username"] == settings.default_admin_username

    # Create a new user
    create_res = await client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "secret123"},
        headers=headers,
    )
    assert create_res.status_code == 201
    alice = create_res.json()
    assert alice["username"] == "alice"

    # Duplicate username fails with 409
    dup_res = await client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "anotherpassword"},
        headers=headers,
    )
    assert dup_res.status_code == 409

    # Newly created user can log in
    alice_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret123"},
    )
    assert alice_login.status_code == 200
    assert alice_login.json()["user"]["id"] == alice["id"]

    # List users returns both admin and alice
    list_res = await client.get("/api/v1/users", headers=headers)
    assert list_res.status_code == 200
    usernames = [u["username"] for u in list_res.json()]
    assert usernames == [settings.default_admin_username, "alice"]

    # Cannot delete self
    self_delete = await client.delete(f"/api/v1/users/{admin_id}", headers=headers)
    assert self_delete.status_code == 400

    # Delete alice succeeds
    delete_res = await client.delete(f"/api/v1/users/{alice['id']}", headers=headers)
    assert delete_res.status_code == 204

    # Alice can no longer log in or access /me with previous token
    alice_me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {alice_login.json()['access_token']}"},
    )
    assert alice_me.status_code == 401

    list_after = await client.get("/api/v1/users", headers=headers)
    assert [u["username"] for u in list_after.json()] == [settings.default_admin_username]
