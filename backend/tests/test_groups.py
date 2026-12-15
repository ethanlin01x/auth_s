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


async def test_groups_require_authentication(client: AsyncClient) -> None:
    res = await client.get("/api/v1/groups")
    assert res.status_code == 401


async def test_group_and_membership_lifecycle(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    assert login_res.status_code == 200
    admin_id = login_res.json()["user"]["id"]
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Create a second user
    alice_res = await client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "secret123"},
        headers=headers,
    )
    assert alice_res.status_code == 201
    alice_id = alice_res.json()["id"]

    # Create group
    group_res = await client.post(
        "/api/v1/groups",
        json={"name": "data-engineers"},
        headers=headers,
    )
    assert group_res.status_code == 201
    group = group_res.json()
    assert group["name"] == "data-engineers"
    assert group["members"] == []

    # Duplicate group fails with 409
    dup_res = await client.post(
        "/api/v1/groups",
        json={"name": "data-engineers"},
        headers=headers,
    )
    assert dup_res.status_code == 409

    # Add unknown user fails with 404
    missing_user = await client.post(
        f"/api/v1/groups/{group['id']}/members",
        json={"user_id": str(uuid4())},
        headers=headers,
    )
    assert missing_user.status_code == 404

    # Add admin and alice to group
    add_admin = await client.post(
        f"/api/v1/groups/{group['id']}/members",
        json={"user_id": admin_id},
        headers=headers,
    )
    assert add_admin.status_code == 201

    add_alice = await client.post(
        f"/api/v1/groups/{group['id']}/members",
        json={"user_id": alice_id},
        headers=headers,
    )
    assert add_alice.status_code == 201
    assert [m["username"] for m in add_alice.json()["members"]] == [
        settings.default_admin_username,
        "alice",
    ]

    # Duplicate membership fails with 409
    dup_member = await client.post(
        f"/api/v1/groups/{group['id']}/members",
        json={"user_id": alice_id},
        headers=headers,
    )
    assert dup_member.status_code == 409

    # Verify /auth/me and /users include group membership
    me_res = await client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert [g["name"] for g in me_res.json()["groups"]] == ["data-engineers"]

    users_res = await client.get("/api/v1/users", headers=headers)
    assert users_res.status_code == 200
    alice_entry = next(u for u in users_res.json() if u["id"] == alice_id)
    assert [g["name"] for g in alice_entry["groups"]] == ["data-engineers"]

    # Remove alice from group
    remove_alice = await client.delete(
        f"/api/v1/groups/{group['id']}/members/{alice_id}",
        headers=headers,
    )
    assert remove_alice.status_code == 204

    # Removing again fails with 404
    remove_again = await client.delete(
        f"/api/v1/groups/{group['id']}/members/{alice_id}",
        headers=headers,
    )
    assert remove_again.status_code == 404

    # Delete group cleans up membership for remaining members too
    delete_group = await client.delete(f"/api/v1/groups/{group['id']}", headers=headers)
    assert delete_group.status_code == 204

    me_after = await client.get("/api/v1/auth/me", headers=headers)
    assert me_after.json()["groups"] == []
