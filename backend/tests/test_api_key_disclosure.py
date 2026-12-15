import logging
from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.base import Base
from app.db.seed import seed_default_global_data_actions, seed_default_user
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
        await seed_default_global_data_actions(seed_session)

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


async def _login(client: AsyncClient, username: str, password: str) -> dict[str, str]:
    res = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def test_api_key_callers_only_get_decisions(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="app.audit")
    settings = get_settings()
    admin_h = await _login(client, settings.default_admin_username, settings.default_admin_password)

    alice = (
        await client.post(
            "/api/v1/users",
            json={"username": "alice_leak", "password": "password123"},
            headers=admin_h,
        )
    ).json()
    group = (
        await client.post("/api/v1/groups", json={"name": "secret-team"}, headers=admin_h)
    ).json()
    await client.post(
        f"/api/v1/groups/{group['id']}/members", json={"user_id": alice["id"]}, headers=admin_h
    )

    partner = (
        await client.post("/api/v1/apps", json={"name": "partner-app"}, headers=admin_h)
    ).json()
    read_action = (
        await client.post(
            f"/api/v1/apps/{partner['id']}/actions", json={"name": "read"}, headers=admin_h
        )
    ).json()
    await client.patch(
        f"/api/v1/apps/{partner['id']}/actions/{read_action['id']}",
        json={"is_public": True},
        headers=admin_h,
    )
    key = (
        await client.post(
            f"/api/v1/apps/{partner['id']}/api-keys", json={"name": "k"}, headers=admin_h
        )
    ).json()["api_key"]
    app_h = {"X-API-Key": key}

    # src_in is granted to the APP; src_out is not (but alice has `insert` there)
    src_in = (
        await client.post("/api/v1/data/sources", json={"name": "src_in"}, headers=admin_h)
    ).json()
    src_out = (
        await client.post("/api/v1/data/sources", json={"name": "src_out"}, headers=admin_h)
    ).json()
    in_select = next(a["id"] for a in src_in["actions"] if a["name"] == "select")
    out_insert = next(a["id"] for a in src_out["actions"] if a["name"] == "insert")
    for target, action_id, subject_type, subject_id in [
        (src_in, in_select, "app", partner["id"]),
        (src_out, out_insert, "user", alice["id"]),
    ]:
        assert (
            await client.post(
                "/api/v1/data/grants",
                json={
                    "target_type": "source",
                    "target_id": target["id"],
                    "action_id": action_id,
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                },
                headers=admin_h,
            )
        ).status_code == 201

    async def data_check(body: dict[str, object]) -> object:
        res = await client.post("/api/v1/pdp/data/check", json=body, headers=app_h)
        assert res.status_code == 200
        return res.json()

    # Decisions only; the user's rights outside the APP's scope are not revealed
    assert await data_check(
        {"target_type": "source", "target_id": src_in["id"], "action": "select"}
    ) == {"allowed": True}
    assert await data_check(
        {
            "target_type": "source",
            "target_id": src_out["id"],
            "action": "insert",
            "user": "alice_leak",
        }
    ) == {"allowed": False}
    # Unknown nodes and users look exactly like a deny
    assert await data_check(
        {"target_type": "source", "target_id": str(uuid4()), "action": "select"}
    ) == {"allowed": False}
    assert await data_check(
        {
            "target_type": "source",
            "target_id": src_in["id"],
            "action": "select",
            "user_id": str(uuid4()),
        }
    ) == {"allowed": False}

    for target_id in (src_out["id"], str(uuid4())):
        node_perms = await client.get(
            "/api/v1/pdp/data/permissions",
            params={"target_type": "source", "target_id": target_id},
            headers=app_h,
        )
        assert node_perms.json() == {"allowed_actions": []}

    app_check = await client.post(
        "/api/v1/pdp/data/app-check",
        json={"target_type": "source", "target_id": src_in["id"], "action": "select"},
        headers=app_h,
    )
    assert app_check.json() == {"allowed": True}

    # Feature permissions: no groups, user IDs or APP owner in the response
    for user in ("alice_leak", "nobody@example.com"):
        check = await client.post(
            "/api/v1/pdp/check", json={"user": user, "action": "read"}, headers=app_h
        )
        assert check.json() == {"allowed": True}
        perms = await client.get("/api/v1/pdp/permissions", params={"user": user}, headers=app_h)
        assert perms.json() == {"allowed_actions": ["read"]}

    # Inventories only contain nodes in the APP's scope, without catalog totals
    app_inventory = (await client.get("/api/v1/pdp/data/app-permissions", headers=app_h)).json()
    assert set(app_inventory) == {"sources"}
    assert [(s["name"], s["allowed_actions"]) for s in app_inventory["sources"]] == [
        ("src_in", ["select"])
    ]
    user_inventory = (
        await client.get(
            "/api/v1/pdp/data/user-permissions", params={"user": "alice_leak"}, headers=app_h
        )
    ).json()
    assert user_inventory == {"sources": []}

    # Data API: no owner details, and grant lists need `manage`
    sources = (await client.get("/api/v1/data/sources", headers=app_h)).json()
    assert [(s["name"], s["owner_id"], s["owner_username"]) for s in sources] == [
        ("src_in", None, None)
    ]
    assert (
        await client.get(
            "/api/v1/data/grants",
            params={"target_type": "source", "target_id": src_in["id"]},
            headers=app_h,
        )
    ).status_code == 403

    # Naming any other APP is rejected the same way whether or not it exists
    assert (
        await client.post(
            "/api/v1/pdp/data/check",
            json={
                "target_type": "source",
                "target_id": src_in["id"],
                "action": "select",
                "app": "some-other-app",
            },
            headers=app_h,
        )
    ).status_code == 403

    # Console sessions keep the full explanation for Permission Testing
    console = await client.post(
        "/api/v1/pdp/data/check",
        json={
            "target_type": "source",
            "target_id": src_out["id"],
            "action": "insert",
            "user": "alice_leak",
        },
        headers=admin_h,
    )
    assert console.json()["mode"] == "user_only"
    assert console.json()["allowed"] is True
    assert console.json()["path"] == "src_out"

    # Every API Key call is audit-logged
    assert any(
        r.name == "app.audit" and "endpoint=data/check" in r.getMessage() for r in caplog.records
    )
