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


async def test_console_rbac_admin_vs_owner_scoping(client: AsyncClient) -> None:
    settings = get_settings()
    admin_headers = await _login(
        client,
        settings.default_admin_username,
        settings.default_admin_password,
    )

    me_admin = await client.get("/api/v1/auth/me", headers=admin_headers)
    assert me_admin.status_code == 200
    assert me_admin.json()["is_admin"] is True

    # Admin creates two non-admin users (alice, bob) and a group
    alice_res = await client.post(
        "/api/v1/users",
        json={"username": "alice", "password": "password123"},
        headers=admin_headers,
    )
    assert alice_res.status_code == 201
    alice = alice_res.json()
    assert alice["is_admin"] is False

    bob_res = await client.post(
        "/api/v1/users",
        json={"username": "bob", "password": "password123"},
        headers=admin_headers,
    )
    assert bob_res.status_code == 201
    bob = bob_res.json()

    grp_res = await client.post(
        "/api/v1/groups",
        json={"name": "analysts"},
        headers=admin_headers,
    )
    assert grp_res.status_code == 201
    grp_id = grp_res.json()["id"]

    # Admin creates APPs owned by alice and bob
    alice_app = (
        await client.post(
            "/api/v1/apps",
            json={"name": "alice-bi", "owner_id": alice["id"]},
            headers=admin_headers,
        )
    ).json()
    bob_app = (
        await client.post(
            "/api/v1/apps",
            json={"name": "bob-etl", "owner_id": bob["id"]},
            headers=admin_headers,
        )
    ).json()

    # Admin creates Data Sources owned by alice and bob
    alice_src = (
        await client.post(
            "/api/v1/data/sources",
            json={"name": "alice_warehouse", "owner_id": alice["id"]},
            headers=admin_headers,
        )
    ).json()
    assert alice_src["owner_id"] == alice["id"]
    assert alice_src["owner_username"] == "alice"

    bob_src = (
        await client.post(
            "/api/v1/data/sources",
            json={"name": "bob_lake", "owner_id": bob["id"]},
            headers=admin_headers,
        )
    ).json()
    assert bob_src["owner_username"] == "bob"

    # Log in as alice
    alice_headers = await _login(client, "alice", "password123")

    # 1. Admin-only endpoints reject non-admin with 403
    assert (
        await client.post(
            "/api/v1/users",
            json={"username": "charlie", "password": "password123"},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/users/{bob['id']}", headers=alice_headers)
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/users/{bob['id']}",
            json={"is_admin": True},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.post("/api/v1/groups", json={"name": "rogue"}, headers=alice_headers)
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/groups/{grp_id}", headers=alice_headers)
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/groups/{grp_id}/members",
            json={"user_id": bob["id"]},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/data/global-actions",
            json={"name": "export"},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/apps",
            json={"name": "unauthorized-app"},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/apps/{alice_app['id']}", headers=alice_headers)
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/data/sources",
            json={"name": "unauthorized_src"},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/data/sources/{alice_src['id']}", headers=alice_headers)
    ).status_code == 403

    # 2. Visibility scoping: alice sees ONLY her own APPs and Sources
    alice_apps = (await client.get("/api/v1/apps", headers=alice_headers)).json()
    assert [a["name"] for a in alice_apps] == ["alice-bi"]

    # Lightweight /apps/options exposes all APPs for Source Owner grant selection
    app_options = (await client.get("/api/v1/apps/options", headers=alice_headers)).json()
    assert sorted(a["name"] for a in app_options) == ["alice-bi", "bob-etl"]

    alice_sources = (await client.get("/api/v1/data/sources", headers=alice_headers)).json()
    assert [s["name"] for s in alice_sources] == ["alice_warehouse"]

    # Admin sees all APPs and Sources
    admin_apps = (await client.get("/api/v1/apps", headers=admin_headers)).json()
    assert sorted(a["name"] for a in admin_apps) == ["alice-bi", "bob-etl"]
    admin_sources = (await client.get("/api/v1/data/sources", headers=admin_headers)).json()
    assert sorted(s["name"] for s in admin_sources) == ["alice_warehouse", "bob_lake"]

    # 3. Alice CAN manage her own APP actions & bindings, but NOT bob's APP
    act_res = await client.post(
        f"/api/v1/apps/{alice_app['id']}/actions",
        json={"name": "read", "is_public": True},
        headers=alice_headers,
    )
    assert act_res.status_code == 201
    alice_action_id = act_res.json()["id"]

    bind_res = await client.post(
        f"/api/v1/apps/{alice_app['id']}/actions/{alice_action_id}/groups",
        json={"group_id": grp_id},
        headers=alice_headers,
    )
    assert bind_res.status_code == 201

    assert (
        await client.post(
            f"/api/v1/apps/{bob_app['id']}/actions",
            json={"name": "read"},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/apps/{bob_app['id']}/actions", headers=alice_headers)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/data/grants/by-app/{bob_app['id']}", headers=alice_headers)
    ).status_code == 403

    # 4. Alice CAN manage Resources, Documents, custom Actions & Grants in her own Source
    res_create = await client.post(
        f"/api/v1/data/sources/{alice_src['id']}/resources",
        json={"name": "orders"},
        headers=alice_headers,
    )
    assert res_create.status_code == 201
    alice_res_id = res_create.json()["id"]

    doc_create = await client.post(
        f"/api/v1/data/resources/{alice_res_id}/documents",
        json={"name": "orders_2026"},
        headers=alice_headers,
    )
    assert doc_create.status_code == 201

    alice_select_id = next(a["id"] for a in alice_src["actions"] if a["name"] == "select")
    # Alice can even grant her Source to bob's APP
    grant_res = await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "source",
            "target_id": alice_src["id"],
            "action_id": alice_select_id,
            "subject_type": "app",
            "subject_id": bob_app["id"],
        },
        headers=alice_headers,
    )
    assert grant_res.status_code == 201
    grant_id = grant_res.json()["id"]

    # Alice CANNOT manage bob's Source
    assert (
        await client.post(
            f"/api/v1/data/sources/{bob_src['id']}/resources",
            json={"name": "hacked"},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/data/grants",
            params={"target_type": "source", "target_id": bob_src["id"]},
            headers=alice_headers,
        )
    ).status_code == 403

    # Bob CANNOT revoke grant on alice's Source even though it targets bob's APP
    bob_headers = await _login(client, "bob", "password123")
    assert (
        await client.delete(f"/api/v1/data/grants/{grant_id}", headers=bob_headers)
    ).status_code == 403
    # Bob CAN view grants targeting his own APP
    bob_app_grants = await client.get(
        f"/api/v1/data/grants/by-app/{bob_app['id']}",
        headers=bob_headers,
    )
    assert bob_app_grants.status_code == 200
    assert len(bob_app_grants.json()) == 1

    # 5. PDP Permission Tester endpoints are scoped to owned APPs & Sources
    assert (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"app_id": alice_app["id"], "user": "alice"},
            headers=alice_headers,
        )
    ).status_code == 200
    assert (
        await client.get(
            "/api/v1/pdp/permissions",
            params={"app_id": bob_app["id"], "user": "alice"},
            headers=alice_headers,
        )
    ).status_code == 403

    assert (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "target_type": "source",
                "target_id": alice_src["id"],
                "user": "alice",
                "app_id": alice_app["id"],
            },
            headers=alice_headers,
        )
    ).status_code == 200
    assert (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "target_type": "source",
                "target_id": bob_src["id"],
                "user": "alice",
            },
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "target_type": "source",
                "target_id": alice_src["id"],
                "app_id": bob_app["id"],
            },
            headers=alice_headers,
        )
    ).status_code == 403

    # Inventory endpoint returns ONLY alice's Sources for alice
    inv = await client.get(
        "/api/v1/pdp/data/user-permissions",
        params={"user": "alice"},
        headers=alice_headers,
    )
    assert inv.status_code == 200
    assert [s["name"] for s in inv.json()["sources"]] == ["alice_warehouse"]

    # Explicit other source_id or app_id in inventory returns 403
    assert (
        await client.get(
            "/api/v1/pdp/data/user-permissions",
            params={"user": "alice", "source_id": bob_src["id"]},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/pdp/data/user-permissions",
            params={"user": "alice", "app_id": bob_app["id"]},
            headers=alice_headers,
        )
    ).status_code == 403


async def test_delete_source_owner_conflict_and_admin_promotion(client: AsyncClient) -> None:
    settings = get_settings()
    admin_headers = await _login(
        client,
        settings.default_admin_username,
        settings.default_admin_password,
    )
    admin_id = (await client.get("/api/v1/auth/me", headers=admin_headers)).json()["id"]

    # Cannot demote self
    self_demote = await client.patch(
        f"/api/v1/users/{admin_id}",
        json={"is_admin": False},
        headers=admin_headers,
    )
    assert self_demote.status_code == 400

    # Create a user who owns a Source -> cannot delete user until Source is removed
    dave = (
        await client.post(
            "/api/v1/users",
            json={"username": "dave", "password": "password123"},
            headers=admin_headers,
        )
    ).json()
    src = (
        await client.post(
            "/api/v1/data/sources",
            json={"name": "dave_src", "owner_id": dave["id"]},
            headers=admin_headers,
        )
    ).json()

    del_conflict = await client.delete(f"/api/v1/users/{dave['id']}", headers=admin_headers)
    assert del_conflict.status_code == 409

    # Promote dave to Admin -> dave can now delete his own Source
    promote = await client.patch(
        f"/api/v1/users/{dave['id']}",
        json={"is_admin": True},
        headers=admin_headers,
    )
    assert promote.status_code == 200
    assert promote.json()["is_admin"] is True

    dave_headers = await _login(client, "dave", "password123")
    del_src = await client.delete(f"/api/v1/data/sources/{src['id']}", headers=dave_headers)
    assert del_src.status_code == 204

    # Now admin can delete dave
    del_ok = await client.delete(f"/api/v1/users/{dave['id']}", headers=admin_headers)
    assert del_ok.status_code == 204


async def test_transfer_app_and_source_owner(client: AsyncClient) -> None:
    settings = get_settings()
    admin_headers = await _login(
        client,
        settings.default_admin_username,
        settings.default_admin_password,
    )

    alice = (
        await client.post(
            "/api/v1/users",
            json={"username": "alice_owner", "password": "password123"},
            headers=admin_headers,
        )
    ).json()
    bob = (
        await client.post(
            "/api/v1/users",
            json={"username": "bob_owner", "password": "password123"},
            headers=admin_headers,
        )
    ).json()

    app_obj = (
        await client.post(
            "/api/v1/apps",
            json={"name": "transfer-app", "owner_id": alice["id"]},
            headers=admin_headers,
        )
    ).json()
    src_obj = (
        await client.post(
            "/api/v1/data/sources",
            json={"name": "transfer_src", "owner_id": alice["id"]},
            headers=admin_headers,
        )
    ).json()

    alice_headers = await _login(client, "alice_owner", "password123")
    bob_headers = await _login(client, "bob_owner", "password123")

    # Non-admin cannot transfer APP or Source owner
    assert (
        await client.patch(
            f"/api/v1/apps/{app_obj['id']}",
            json={"owner_id": bob["id"]},
            headers=alice_headers,
        )
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/data/sources/{src_obj['id']}",
            json={"owner_id": bob["id"]},
            headers=alice_headers,
        )
    ).status_code == 403

    # Admin transfers both APP and Source from alice -> bob
    app_updated = await client.patch(
        f"/api/v1/apps/{app_obj['id']}",
        json={"owner_id": bob["id"]},
        headers=admin_headers,
    )
    assert app_updated.status_code == 200
    assert app_updated.json()["owner_id"] == bob["id"]
    assert app_updated.json()["owner_username"] == "bob_owner"

    src_updated = await client.patch(
        f"/api/v1/data/sources/{src_obj['id']}",
        json={"owner_id": bob["id"]},
        headers=admin_headers,
    )
    assert src_updated.status_code == 200
    assert src_updated.json()["owner_id"] == bob["id"]
    assert src_updated.json()["owner_username"] == "bob_owner"

    # Visibility & permissions immediately move from alice to bob
    assert (await client.get("/api/v1/apps", headers=alice_headers)).json() == []
    assert (await client.get("/api/v1/data/sources", headers=alice_headers)).json() == []

    bob_apps = (await client.get("/api/v1/apps", headers=bob_headers)).json()
    assert [a["name"] for a in bob_apps] == ["transfer-app"]
    bob_sources = (await client.get("/api/v1/data/sources", headers=bob_headers)).json()
    assert [s["name"] for s in bob_sources] == ["transfer_src"]

    # Bob can now manage both; alice gets 403
    assert (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions",
            json={"name": "read"},
            headers=bob_headers,
        )
    ).status_code == 201
    assert (
        await client.post(
            f"/api/v1/data/sources/{src_obj['id']}/resources",
            json={"name": "orders"},
            headers=bob_headers,
        )
    ).status_code == 201
    assert (
        await client.post(
            f"/api/v1/data/sources/{src_obj['id']}/resources",
            json={"name": "blocked"},
            headers=alice_headers,
        )
    ).status_code == 403

    # Alice no longer owns any APP or Source -> can now be deleted cleanly
    assert (
        await client.delete(f"/api/v1/users/{alice['id']}", headers=admin_headers)
    ).status_code == 204
