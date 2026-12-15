from collections.abc import AsyncGenerator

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


async def test_app_api_key_lifecycle_and_data_api_authorization(client: AsyncClient) -> None:
    settings = get_settings()
    admin_h = await _login(
        client,
        settings.default_admin_username,
        settings.default_admin_password,
    )

    # Create a non-admin owner (alice) and another user (bob)
    alice = (
        await client.post(
            "/api/v1/users",
            json={"username": "alice_api", "password": "password123"},
            headers=admin_h,
        )
    ).json()
    bob = (
        await client.post(
            "/api/v1/users",
            json={"username": "bob_api", "password": "password123"},
            headers=admin_h,
        )
    ).json()

    app_a = (
        await client.post(
            "/api/v1/apps",
            json={"name": "etl-service", "owner_id": alice["id"]},
            headers=admin_h,
        )
    ).json()
    app_b = (
        await client.post(
            "/api/v1/apps",
            json={"name": "other-service", "owner_id": bob["id"]},
            headers=admin_h,
        )
    ).json()

    alice_h = await _login(client, "alice_api", "password123")
    bob_h = await _login(client, "bob_api", "password123")

    # Bob cannot create or list API keys for Alice's APP
    assert (
        await client.post(
            f"/api/v1/apps/{app_a['id']}/api-keys",
            json={"name": "rogue-key"},
            headers=bob_h,
        )
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/apps/{app_a['id']}/api-keys", headers=bob_h)
    ).status_code == 403

    # Alice (APP Owner) creates an API Key for app_a
    key_res = await client.post(
        f"/api/v1/apps/{app_a['id']}/api-keys",
        json={"name": "prod-worker", "expires_in_days": 30},
        headers=alice_h,
    )
    assert key_res.status_code == 201
    key_data = key_res.json()
    raw_key = key_data["api_key"]
    assert raw_key.startswith("pdp_app_")
    assert key_data["key_prefix"] == raw_key[:16]

    # Subsequent list hides plaintext api_key
    list_keys = await client.get(f"/api/v1/apps/{app_a['id']}/api-keys", headers=alice_h)
    assert list_keys.status_code == 200
    assert len(list_keys.json()) == 1
    assert "api_key" not in list_keys.json()[0]

    # Invalid API Key is rejected with 401
    assert (
        await client.get("/api/v1/data/sources", headers={"X-API-Key": "pdp_app_invalid"})
    ).status_code == 401

    app_a_h = {"X-API-Key": raw_key}

    # Create two Data Sources (src1, src2) with custom 'write' action on src1
    src1 = (
        await client.post("/api/v1/data/sources", json={"name": "warehouse_1"}, headers=admin_h)
    ).json()
    src2 = (
        await client.post("/api/v1/data/sources", json={"name": "warehouse_2"}, headers=admin_h)
    ).json()
    write_act = (
        await client.post(
            f"/api/v1/data/sources/{src1['id']}/actions",
            json={"name": "write"},
            headers=admin_h,
        )
    ).json()
    src1_actions = {a["name"]: a["id"] for a in src1["actions"]}
    src1_actions["write"] = write_act["id"]

    res1 = (
        await client.post(
            f"/api/v1/data/sources/{src1['id']}/resources",
            json={"name": "orders"},
            headers=admin_h,
        )
    ).json()

    # Before any grants: app_a sees 0 sources and cannot create/delete/read grants
    assert (await client.get("/api/v1/data/sources", headers=app_a_h)).json() == []
    assert (
        await client.post(
            f"/api/v1/data/sources/{src1['id']}/resources",
            json={"name": "blocked"},
            headers=app_a_h,
        )
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/data/grants",
            params={"target_type": "source", "target_id": src1["id"]},
            headers=app_a_h,
        )
    ).status_code == 403
    # Admin-only endpoints reject APP API Key
    assert (
        await client.post("/api/v1/data/sources", json={"name": "nope"}, headers=app_a_h)
    ).status_code == 401

    # Grant app_a ONLY 'select' on res1 -> can read src1/res1 & grants, CANNOT write or delete
    assert (
        await client.post(
            "/api/v1/data/grants",
            json={
                "target_type": "resource",
                "target_id": res1["id"],
                "action_id": src1_actions["select"],
                "subject_type": "app",
                "subject_id": app_a["id"],
            },
            headers=admin_h,
        )
    ).status_code == 201

    visible_sources = (await client.get("/api/v1/data/sources", headers=app_a_h)).json()
    assert [s["name"] for s in visible_sources] == ["warehouse_1"]
    assert [r["name"] for r in visible_sources[0]["resources"]] == ["orders"]

    assert (
        await client.get(
            "/api/v1/data/grants",
            params={"target_type": "resource", "target_id": res1["id"]},
            headers=app_a_h,
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/data/resources/{res1['id']}/documents",
            json={"name": "doc_no_write"},
            headers=app_a_h,
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/data/resources/{res1['id']}", headers=app_a_h)
    ).status_code == 403

    # Grant app_a 'write' on src1 -> can create resources & documents (inherited), still NOT delete
    assert (
        await client.post(
            "/api/v1/data/grants",
            json={
                "target_type": "source",
                "target_id": src1["id"],
                "action_id": src1_actions["write"],
                "subject_type": "app",
                "subject_id": app_a["id"],
            },
            headers=admin_h,
        )
    ).status_code == 201

    created_doc = await client.post(
        f"/api/v1/data/resources/{res1['id']}/documents",
        json={"name": "doc_2026"},
        headers=app_a_h,
    )
    assert created_doc.status_code == 201
    doc_id = created_doc.json()["id"]

    # Still cannot delete without 'delete' or 'manage'
    assert (
        await client.delete(f"/api/v1/data/documents/{doc_id}", headers=app_a_h)
    ).status_code == 403

    # Grant app_a 'delete' on res1 -> can now delete doc_id under res1 (inherited)
    assert (
        await client.post(
            "/api/v1/data/grants",
            json={
                "target_type": "resource",
                "target_id": res1["id"],
                "action_id": src1_actions["delete"],
                "subject_type": "app",
                "subject_id": app_a["id"],
            },
            headers=admin_h,
        )
    ).status_code == 201

    assert (
        await client.delete(f"/api/v1/data/documents/{doc_id}", headers=app_a_h)
    ).status_code == 204

    # APP can query its own grants/by-app, NOT another APP's
    assert (
        await client.get(f"/api/v1/data/grants/by-app/{app_a['id']}", headers=app_a_h)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/data/grants/by-app/{app_b['id']}", headers=app_a_h)
    ).status_code == 403

    # PDP Data APIs with API Key automatically bind to app_a & block impersonating app_b
    # Also grant alice 'select' on src1 so intersection evaluates true
    assert (
        await client.post(
            "/api/v1/data/grants",
            json={
                "target_type": "source",
                "target_id": src1["id"],
                "action_id": src1_actions["select"],
                "subject_type": "user",
                "subject_id": alice["id"],
            },
            headers=admin_h,
        )
    ).status_code == 201

    pdp_inter = await client.get(
        "/api/v1/pdp/data/permissions",
        params={"target_type": "resource", "target_id": res1["id"], "user": "alice_api"},
        headers=app_a_h,
    )
    assert pdp_inter.status_code == 200
    assert pdp_inter.json()["mode"] == "intersection"
    assert pdp_inter.json()["app"]["id"] == app_a["id"]
    assert pdp_inter.json()["allowed_actions"] == ["select"]

    # APP-only PDP check without repeating app_id in body
    pdp_check = await client.post(
        "/api/v1/pdp/data/check",
        json={"target_type": "resource", "target_id": res1["id"], "action": "write"},
        headers=app_a_h,
    )
    assert pdp_check.status_code == 200
    assert pdp_check.json()["mode"] == "app_only"
    assert pdp_check.json()["allowed"] is True

    # Cannot impersonate app_b via PDP query
    assert (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "target_type": "resource",
                "target_id": res1["id"],
                "app_id": app_b["id"],
            },
            headers=app_a_h,
        )
    ).status_code == 403

    # Cannot query src2 with write via app_a
    assert (
        await client.post(
            f"/api/v1/data/sources/{src2['id']}/resources",
            json={"name": "no_access"},
            headers=app_a_h,
        )
    ).status_code == 403

    # Verify last_used_at was populated and revoking immediately invalidates the key
    refreshed_keys = (
        await client.get(f"/api/v1/apps/{app_a['id']}/api-keys", headers=alice_h)
    ).json()
    assert refreshed_keys[0]["last_used_at"] is not None

    revoke_res = await client.delete(
        f"/api/v1/apps/{app_a['id']}/api-keys/{key_data['id']}",
        headers=alice_h,
    )
    assert revoke_res.status_code == 204

    assert (await client.get("/api/v1/data/sources", headers=app_a_h)).status_code == 401
