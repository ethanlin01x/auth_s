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


async def test_app_actions_group_bindings_and_pdp_queries(client: AsyncClient) -> None:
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

    # Create users alice & bob
    alice = (
        await client.post(
            "/api/v1/users",
            json={"username": "alice", "password": "secret123"},
            headers=headers,
        )
    ).json()
    bob = (
        await client.post(
            "/api/v1/users",
            json={"username": "bob", "password": "secret123"},
            headers=headers,
        )
    ).json()

    # Create groups analysts & engineers
    analysts = (
        await client.post("/api/v1/groups", json={"name": "analysts"}, headers=headers)
    ).json()
    engineers = (
        await client.post("/api/v1/groups", json={"name": "engineers"}, headers=headers)
    ).json()

    # alice -> analysts + engineers; bob -> analysts only
    await client.post(
        f"/api/v1/groups/{analysts['id']}/members",
        json={"user_id": alice["id"]},
        headers=headers,
    )
    await client.post(
        f"/api/v1/groups/{engineers['id']}/members",
        json={"user_id": alice["id"]},
        headers=headers,
    )
    await client.post(
        f"/api/v1/groups/{analysts['id']}/members",
        json={"user_id": bob["id"]},
        headers=headers,
    )

    # Create APP and configure actions
    app_obj = (
        await client.post("/api/v1/apps", json={"name": "warehouse-bi"}, headers=headers)
    ).json()
    read_action = (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions",
            json={"name": "read"},
            headers=headers,
        )
    ).json()
    write_action = (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions",
            json={"name": "write"},
            headers=headers,
        )
    ).json()
    mgmt_action = (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions",
            json={"name": "management"},
            headers=headers,
        )
    ).json()

    # Duplicate action fails with 409
    dup_action = await client.post(
        f"/api/v1/apps/{app_obj['id']}/actions",
        json={"name": "READ"},
        headers=headers,
    )
    assert dup_action.status_code == 409

    # Bind analysts -> read; engineers -> read + write
    assert (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions/{read_action['id']}/groups",
            json={"group_id": analysts["id"]},
            headers=headers,
        )
    ).status_code == 201
    assert (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions/{read_action['id']}/groups",
            json={"group_id": engineers["id"]},
            headers=headers,
        )
    ).status_code == 201
    assert (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions/{write_action['id']}/groups",
            json={"group_id": engineers["id"]},
            headers=headers,
        )
    ).status_code == 201

    # Duplicate binding fails with 409
    dup_bind = await client.post(
        f"/api/v1/apps/{app_obj['id']}/actions/{write_action['id']}/groups",
        json={"group_id": engineers["id"]},
        headers=headers,
    )
    assert dup_bind.status_code == 409

    # Query alice permissions -> read (analysts + engineers), write (engineers), not management
    alice_perms = (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"user_id": alice["id"], "app_id": app_obj["id"]},
            headers=headers,
        )
    ).json()
    assert alice_perms["allowed_actions"] == ["read", "write"]
    read_decision = next(a for a in alice_perms["actions"] if a["name"] == "read")
    assert [g["name"] for g in read_decision["granted_by_groups"]] == ["analysts", "engineers"]

    # Query bob permissions -> read only
    bob_perms = (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"user_id": bob["id"], "app_id": app_obj["id"]},
            headers=headers,
        )
    ).json()
    assert bob_perms["allowed_actions"] == ["read"]

    # Single decision check API
    check_write_bob = (
        await client.post(
            "/api/v1/pdp/check",
            json={"user_id": bob["id"], "app_id": app_obj["id"], "action": "write"},
            headers=headers,
        )
    ).json()
    assert check_write_bob["action_exists"] is True
    assert check_write_bob["allowed"] is False

    check_write_alice = (
        await client.post(
            "/api/v1/pdp/check",
            json={"user_id": alice["id"], "app_id": app_obj["id"], "action": "write"},
            headers=headers,
        )
    ).json()
    assert check_write_alice["allowed"] is True

    check_unknown = (
        await client.post(
            "/api/v1/pdp/check",
            json={"user_id": alice["id"], "app_id": app_obj["id"], "action": "nonexistent"},
            headers=headers,
        )
    ).json()
    assert check_unknown["action_exists"] is False
    assert check_unknown["allowed"] is False

    # Unbind engineers from write -> alice loses write immediately
    assert (
        await client.delete(
            f"/api/v1/apps/{app_obj['id']}/actions/{write_action['id']}/groups/{engineers['id']}",
            headers=headers,
        )
    ).status_code == 204
    alice_after_unbind = (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"user_id": alice["id"], "app_id": app_obj["id"]},
            headers=headers,
        )
    ).json()
    assert alice_after_unbind["allowed_actions"] == ["read"]

    # Delete management action
    assert (
        await client.delete(
            f"/api/v1/apps/{app_obj['id']}/actions/{mgmt_action['id']}",
            headers=headers,
        )
    ).status_code == 204
    actions_after = (
        await client.get(f"/api/v1/apps/{app_obj['id']}/actions", headers=headers)
    ).json()
    assert [a["name"] for a in actions_after] == ["read", "write"]


async def test_public_action_allows_any_user_without_groups(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Create a user with zero group memberships
    guest = (
        await client.post(
            "/api/v1/users",
            json={"username": "guest", "password": "secret123"},
            headers=headers,
        )
    ).json()

    app_obj = (
        await client.post("/api/v1/apps", json={"name": "public-catalog"}, headers=headers)
    ).json()
    read_action = (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions",
            json={"name": "read"},
            headers=headers,
        )
    ).json()
    assert read_action["is_public"] is False

    # Initially denied for guest
    before = (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"user_id": guest["id"], "app_id": app_obj["id"]},
            headers=headers,
        )
    ).json()
    assert before["allowed_actions"] == []

    # Toggle public ON
    patched_on = (
        await client.patch(
            f"/api/v1/apps/{app_obj['id']}/actions/{read_action['id']}",
            json={"is_public": True},
            headers=headers,
        )
    ).json()
    assert patched_on["is_public"] is True

    after_on = (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"user_id": guest["id"], "app_id": app_obj["id"]},
            headers=headers,
        )
    ).json()
    assert after_on["allowed_actions"] == ["read"]
    assert after_on["actions"][0]["via_public"] is True

    chk = (
        await client.post(
            "/api/v1/pdp/check",
            json={"user_id": guest["id"], "app_id": app_obj["id"], "action": "read"},
            headers=headers,
        )
    ).json()
    assert chk["allowed"] is True
    assert chk["via_public"] is True

    # Toggle public OFF
    patched_off = (
        await client.patch(
            f"/api/v1/apps/{app_obj['id']}/actions/{read_action['id']}",
            json={"is_public": False},
            headers=headers,
        )
    ).json()
    assert patched_off["is_public"] is False

    after_off = (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"user_id": guest["id"], "app_id": app_obj["id"]},
            headers=headers,
        )
    ).json()
    assert after_off["allowed_actions"] == []


async def test_user_fuzzy_search_and_external_user_pdp_query(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    await client.post(
        "/api/v1/users",
        json={"username": "alice_wang", "password": "secret123"},
        headers=headers,
    )
    await client.post(
        "/api/v1/users",
        json={"username": "bob_chen", "password": "secret123"},
        headers=headers,
    )

    # Fuzzy search by substring (case-insensitive)
    search_res = await client.get("/api/v1/users", params={"q": "ALICE"}, headers=headers)
    assert search_res.status_code == 200
    assert [u["username"] for u in search_res.json()] == ["alice_wang"]

    # Create APP with public read and private write
    app_obj = (
        await client.post("/api/v1/apps", json={"name": "open-lake"}, headers=headers)
    ).json()
    await client.post(
        f"/api/v1/apps/{app_obj['id']}/actions",
        json={"name": "read", "is_public": True},
        headers=headers,
    )
    await client.post(
        f"/api/v1/apps/{app_obj['id']}/actions",
        json={"name": "write", "is_public": False},
        headers=headers,
    )

    # Query internal user by username string
    internal_res = await client.get(
        "/api/v1/pdp/permissions",
        params={"user": "alice_wang", "app_id": app_obj["id"]},
        headers=headers,
    )
    assert internal_res.status_code == 200
    internal_data = internal_res.json()
    assert internal_data["user"]["is_external"] is False
    assert internal_data["user"]["username"] == "alice_wang"
    assert internal_data["allowed_actions"] == ["read"]

    # Query external user (email with @ and .)
    ext_res = await client.get(
        "/api/v1/pdp/permissions",
        params={"user": "partner@external.io", "app_id": app_obj["id"]},
        headers=headers,
    )
    assert ext_res.status_code == 200
    ext_data = ext_res.json()
    assert ext_data["user"]["is_external"] is True
    assert ext_data["user"]["id"] is None
    assert ext_data["user"]["username"] == "partner@external.io"
    assert ext_data["user"]["spicedb_subject"].startswith("user:ext/sha256/")
    assert ext_data["allowed_actions"] == ["read"]

    # Check API with external user string
    ext_chk = await client.post(
        "/api/v1/pdp/check",
        json={"user": "partner_01", "app_id": app_obj["id"], "action": "read"},
        headers=headers,
    )
    assert ext_chk.status_code == 200
    assert ext_chk.json()["is_external"] is True
    assert ext_chk.json()["allowed"] is True
    assert ext_chk.json()["via_public"] is True
