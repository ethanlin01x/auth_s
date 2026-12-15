from collections.abc import AsyncGenerator
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.base import Base
from app.db.global_actions import sync_global_data_actions
from app.db.seed import seed_default_global_data_actions, seed_default_user
from app.db.session import get_db
from app.main import app
from app.models.data import DataSourceAction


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


async def test_three_tier_data_hierarchy_dynamic_actions_and_inheritance(
    client: AsyncClient,
) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Users & Group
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
    analysts = (
        await client.post("/api/v1/groups", json={"name": "analysts"}, headers=headers)
    ).json()
    await client.post(
        f"/api/v1/groups/{analysts['id']}/members",
        json={"user_id": alice["id"]},
        headers=headers,
    )

    # 1. Create Source -> automatically gets baseline actions
    src_res = await client.post(
        "/api/v1/data/sources",
        json={"name": "postgres_prod"},
        headers=headers,
    )
    assert src_res.status_code == 201
    source = src_res.json()
    assert sorted(a["name"] for a in source["actions"]) == [
        "delete",
        "insert",
        "manage",
        "select",
        "update",
    ]
    actions_by_name = {a["name"]: a for a in source["actions"]}

    # 2. Create Resource and 2 Documents
    res_finance = (
        await client.post(
            f"/api/v1/data/sources/{source['id']}/resources",
            json={"name": "finance"},
            headers=headers,
        )
    ).json()
    doc_orders = (
        await client.post(
            f"/api/v1/data/resources/{res_finance['id']}/documents",
            json={"name": "orders"},
            headers=headers,
        )
    ).json()
    doc_payroll = (
        await client.post(
            f"/api/v1/data/resources/{res_finance['id']}/documents",
            json={"name": "payroll"},
            headers=headers,
        )
    ).json()

    # 3. Dynamically add a custom action `export` to this Source
    export_action = (
        await client.post(
            f"/api/v1/data/sources/{source['id']}/actions",
            json={"name": "export"},
            headers=headers,
        )
    ).json()
    assert export_action["name"] == "export"

    # 4. Grant `select` on Source -> analysts group (inherits down to Resource & Documents)
    grant_src_select = (
        await client.post(
            "/api/v1/data/grants",
            json={
                "target_type": "source",
                "target_id": source["id"],
                "action_id": actions_by_name["select"]["id"],
                "subject_type": "group",
                "subject_id": analysts["id"],
            },
            headers=headers,
        )
    ).json()

    # 5. Grant `export` on Resource -> public (user:*)
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "resource",
            "target_id": res_finance["id"],
            "action_id": export_action["id"],
            "subject_type": "public",
        },
        headers=headers,
    )

    # 6. Grant `insert` directly on Document `orders` -> bob
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "document",
            "target_id": doc_orders["id"],
            "action_id": actions_by_name["insert"]["id"],
            "subject_type": "user",
            "subject_id": bob["id"],
        },
        headers=headers,
    )

    # Inspect direct vs inherited grants on `orders`
    doc_grants = (
        await client.get(
            "/api/v1/data/grants",
            params={"target_type": "document", "target_id": doc_orders["id"]},
            headers=headers,
        )
    ).json()
    assert len(doc_grants["direct_grants"]) == 1
    assert doc_grants["direct_grants"][0]["action_name"] == "insert"
    assert len(doc_grants["inherited_grants"]) == 2

    # Query PDP for alice on `orders`: select (from Source/group) + export (from Resource/public)
    alice_orders = (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "user": "alice",
                "target_type": "document",
                "target_id": doc_orders["id"],
            },
            headers=headers,
        )
    ).json()
    assert alice_orders["target"]["path"] == "postgres_prod / finance / orders"
    assert sorted(alice_orders["allowed_actions"]) == ["export", "select"]

    # Query PDP for bob on `orders`: insert (direct) + export (public); on `payroll`: export only
    bob_orders = (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "user": "bob",
                "target_type": "document",
                "target_id": doc_orders["id"],
            },
            headers=headers,
        )
    ).json()
    assert sorted(bob_orders["allowed_actions"]) == ["export", "insert"]

    bob_payroll = (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "user": "bob",
                "target_type": "document",
                "target_id": doc_payroll["id"],
            },
            headers=headers,
        )
    ).json()
    assert bob_payroll["allowed_actions"] == ["export"]

    # Query PDP for external user on `orders` -> gets public `export`
    ext_check = (
        await client.post(
            "/api/v1/pdp/data/check",
            json={
                "user": "partner@external.io",
                "target_type": "document",
                "target_id": doc_orders["id"],
                "action": "export",
            },
            headers=headers,
        )
    ).json()
    assert ext_check["is_external"] is True
    assert ext_check["allowed"] is True

    # Revoke Source grant -> alice loses `select` on `orders`
    assert (
        await client.delete(f"/api/v1/data/grants/{grant_src_select['id']}", headers=headers)
    ).status_code == 204

    alice_after = (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "user": "alice",
                "target_type": "document",
                "target_id": doc_orders["id"],
            },
            headers=headers,
        )
    ).json()
    assert alice_after["allowed_actions"] == ["export"]

    # Cleanup Source cascades cleanly
    assert (
        await client.delete(f"/api/v1/data/sources/{source['id']}", headers=headers)
    ).status_code == 204
    assert (await client.get("/api/v1/data/sources", headers=headers)).json() == []


async def test_user_data_inventory_across_multiple_sources(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    alice = (
        await client.post(
            "/api/v1/users",
            json={"username": "alice_inv", "password": "secret123"},
            headers=headers,
        )
    ).json()
    team = (await client.post("/api/v1/groups", json={"name": "data-team"}, headers=headers)).json()
    await client.post(
        f"/api/v1/groups/{team['id']}/members",
        json={"user_id": alice["id"]},
        headers=headers,
    )

    src1 = (
        await client.post("/api/v1/data/sources", json={"name": "lake_a"}, headers=headers)
    ).json()
    src2 = (
        await client.post("/api/v1/data/sources", json={"name": "lake_b"}, headers=headers)
    ).json()
    src1_actions = {a["name"]: a for a in src1["actions"]}
    src2_actions = {a["name"]: a for a in src2["actions"]}

    res1 = (
        await client.post(
            f"/api/v1/data/sources/{src1['id']}/resources",
            json={"name": "sales"},
            headers=headers,
        )
    ).json()
    doc1 = (
        await client.post(
            f"/api/v1/data/resources/{res1['id']}/documents",
            json={"name": "orders"},
            headers=headers,
        )
    ).json()
    res2 = (
        await client.post(
            f"/api/v1/data/sources/{src2['id']}/resources",
            json={"name": "public_bucket"},
            headers=headers,
        )
    ).json()

    # Grant select on lake_a -> data-team, and select on public_bucket -> public (user:*)
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "source",
            "target_id": src1["id"],
            "action_id": src1_actions["select"]["id"],
            "subject_type": "group",
            "subject_id": team["id"],
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "resource",
            "target_id": res2["id"],
            "action_id": src2_actions["select"]["id"],
            "subject_type": "public",
        },
        headers=headers,
    )

    # Full inventory for alice_inv
    inv = (
        await client.get(
            "/api/v1/pdp/data/user-permissions",
            params={"user": "alice_inv"},
            headers=headers,
        )
    ).json()
    assert inv["summary"]["total_sources"] == 2
    assert inv["summary"]["accessible_sources"] == 1
    assert inv["summary"]["accessible_resources"] == 2
    assert inv["summary"]["accessible_documents"] == 1
    lake_a = next(s for s in inv["sources"] if s["name"] == "lake_a")
    assert lake_a["allowed_actions"] == ["select"]
    assert lake_a["resources"][0]["documents"][0]["id"] == doc1["id"]
    assert lake_a["resources"][0]["documents"][0]["allowed_actions"] == ["select"]

    # Action filter `insert` -> 0 accessible
    inv_insert = (
        await client.get(
            "/api/v1/pdp/data/user-permissions",
            params={"user": "alice_inv", "action": "insert"},
            headers=headers,
        )
    ).json()
    assert inv_insert["summary"]["accessible_sources"] == 0
    assert inv_insert["summary"]["accessible_resources"] == 0

    # External user inventory -> sees only public_bucket
    ext_inv = (
        await client.get(
            "/api/v1/pdp/data/user-permissions",
            params={"user": "guest@partner.io"},
            headers=headers,
        )
    ).json()
    assert ext_inv["user"]["is_external"] is True
    assert ext_inv["summary"]["accessible_sources"] == 0
    assert ext_inv["summary"]["accessible_resources"] == 1
    assert ext_inv["summary"]["accessible_documents"] == 0


async def test_app_data_permissions_inheritance_and_cleanup(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    app_obj = (
        await client.post("/api/v1/apps", json={"name": "etl-worker"}, headers=headers)
    ).json()
    src = (
        await client.post("/api/v1/data/sources", json={"name": "warehouse"}, headers=headers)
    ).json()
    actions = {a["name"]: a for a in src["actions"]}
    res = (
        await client.post(
            f"/api/v1/data/sources/{src['id']}/resources",
            json={"name": "billing"},
            headers=headers,
        )
    ).json()
    doc = (
        await client.post(
            f"/api/v1/data/resources/{res['id']}/documents",
            json={"name": "invoices"},
            headers=headers,
        )
    ).json()

    # Public user:* grant on `delete` should NOT grant permission to an APP
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "source",
            "target_id": src["id"],
            "action_id": actions["delete"]["id"],
            "subject_type": "public",
        },
        headers=headers,
    )

    # Grant APP `select` on Source and `insert` on Document
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "source",
            "target_id": src["id"],
            "action_id": actions["select"]["id"],
            "subject_type": "app",
            "subject_id": app_obj["id"],
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "document",
            "target_id": doc["id"],
            "action_id": actions["insert"]["id"],
            "subject_type": "app",
            "subject_id": app_obj["id"],
        },
        headers=headers,
    )

    # List grants by APP
    by_app = (
        await client.get(f"/api/v1/data/grants/by-app/{app_obj['id']}", headers=headers)
    ).json()
    assert len(by_app) == 2
    assert {g["target_name"] for g in by_app} == {"warehouse", "warehouse / billing / invoices"}

    # APP data inventory shows inherited select + direct insert on Document (not public delete)
    inv = (
        await client.get(
            "/api/v1/pdp/data/app-permissions",
            params={"app_id": app_obj["id"]},
            headers=headers,
        )
    ).json()
    assert inv["summary"]["accessible_sources"] == 1
    assert inv["summary"]["accessible_resources"] == 1
    assert inv["summary"]["accessible_documents"] == 1
    assert inv["sources"][0]["allowed_actions"] == ["select"]
    assert inv["sources"][0]["resources"][0]["allowed_actions"] == ["select"]
    assert sorted(inv["sources"][0]["resources"][0]["documents"][0]["allowed_actions"]) == [
        "insert",
        "select",
    ]

    # Single decision check by APP name
    chk_ok = (
        await client.post(
            "/api/v1/pdp/data/app-check",
            json={
                "app": "etl-worker",
                "target_type": "document",
                "target_id": doc["id"],
                "action": "select",
            },
            headers=headers,
        )
    ).json()
    assert chk_ok["allowed"] is True
    assert chk_ok["sources"][0]["subject_type"] == "app"

    chk_denied = (
        await client.post(
            "/api/v1/pdp/data/app-check",
            json={
                "app_id": app_obj["id"],
                "target_type": "resource",
                "target_id": res["id"],
                "action": "insert",
            },
            headers=headers,
        )
    ).json()
    assert chk_denied["allowed"] is False

    # Deleting APP cleans up its data grants
    del_app = await client.delete(f"/api/v1/apps/{app_obj['id']}", headers=headers)
    assert del_app.status_code == 204
    src_grants = (
        await client.get(
            "/api/v1/data/grants",
            params={"target_type": "source", "target_id": src["id"]},
            headers=headers,
        )
    ).json()
    assert [g["subject_type"] for g in src_grants["direct_grants"]] == ["public"]


async def test_user_and_app_intersection_permissions(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    alice = (
        await client.post(
            "/api/v1/users",
            json={"username": "alice_inter", "password": "secret123"},
            headers=headers,
        )
    ).json()
    bi_app = (await client.post("/api/v1/apps", json={"name": "bi-portal"}, headers=headers)).json()
    src = (
        await client.post("/api/v1/data/sources", json={"name": "crm_db"}, headers=headers)
    ).json()
    actions = {a["name"]: a for a in src["actions"]}
    res = (
        await client.post(
            f"/api/v1/data/sources/{src['id']}/resources",
            json={"name": "accounts"},
            headers=headers,
        )
    ).json()
    doc = (
        await client.post(
            f"/api/v1/data/resources/{res['id']}/documents",
            json={"name": "contacts"},
            headers=headers,
        )
    ).json()

    # User alice has: select (Source) + update (Resource)
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "source",
            "target_id": src["id"],
            "action_id": actions["select"]["id"],
            "subject_type": "user",
            "subject_id": alice["id"],
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "resource",
            "target_id": res["id"],
            "action_id": actions["update"]["id"],
            "subject_type": "user",
            "subject_id": alice["id"],
        },
        headers=headers,
    )

    # APP bi-portal has: select (Source) + insert (Document)
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "source",
            "target_id": src["id"],
            "action_id": actions["select"]["id"],
            "subject_type": "app",
            "subject_id": bi_app["id"],
        },
        headers=headers,
    )
    await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "document",
            "target_id": doc["id"],
            "action_id": actions["insert"]["id"],
            "subject_type": "app",
            "subject_id": bi_app["id"],
        },
        headers=headers,
    )

    # 1. Single-target permissions intersection -> only `select`
    perms = (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "user": "alice_inter",
                "app_id": bi_app["id"],
                "target_type": "document",
                "target_id": doc["id"],
            },
            headers=headers,
        )
    ).json()
    assert perms["intersection_mode"] is True
    assert perms["app"]["name"] == "bi-portal"
    assert perms["allowed_actions"] == ["select"]
    by_name = {a["name"]: a for a in perms["actions"]}
    assert by_name["select"]["allowed"] is True
    assert by_name["select"]["user_allowed"] is True
    assert by_name["select"]["app_allowed"] is True
    assert by_name["update"]["allowed"] is False
    assert by_name["update"]["user_allowed"] is True
    assert by_name["update"]["app_allowed"] is False
    assert by_name["insert"]["allowed"] is False
    assert by_name["insert"]["user_allowed"] is False
    assert by_name["insert"]["app_allowed"] is True

    # 2. Single-decision check API with user + app
    chk_sel = (
        await client.post(
            "/api/v1/pdp/data/check",
            json={
                "user": "alice_inter",
                "app": "bi-portal",
                "target_type": "document",
                "target_id": doc["id"],
                "action": "select",
            },
            headers=headers,
        )
    ).json()
    assert chk_sel["intersection_mode"] is True
    assert chk_sel["allowed"] is True

    chk_upd = (
        await client.post(
            "/api/v1/pdp/data/check",
            json={
                "user": "alice_inter",
                "app": "bi-portal",
                "target_type": "document",
                "target_id": doc["id"],
                "action": "update",
            },
            headers=headers,
        )
    ).json()
    assert chk_upd["allowed"] is False
    assert chk_upd["user_allowed"] is True
    assert chk_upd["app_allowed"] is False

    # 3. Full inventory intersection API
    inv = (
        await client.get(
            "/api/v1/pdp/data/user-permissions",
            params={"user": "alice_inter", "app_id": bi_app["id"]},
            headers=headers,
        )
    ).json()
    assert inv["intersection_mode"] is True
    assert inv["mode"] == "intersection"
    assert inv["app"]["name"] == "bi-portal"
    doc_node = inv["sources"][0]["resources"][0]["documents"][0]
    assert doc_node["allowed_actions"] == ["select"]

    # 4. Omitting user switches all unified endpoints into `app_only` mode
    app_only_perms = (
        await client.get(
            "/api/v1/pdp/data/permissions",
            params={
                "app": "bi-portal",
                "target_type": "document",
                "target_id": doc["id"],
            },
            headers=headers,
        )
    ).json()
    assert app_only_perms["mode"] == "app_only"
    assert app_only_perms["user"] is None
    assert app_only_perms["app"]["name"] == "bi-portal"
    assert sorted(app_only_perms["allowed_actions"]) == ["insert", "select"]

    app_only_check = (
        await client.post(
            "/api/v1/pdp/data/check",
            json={
                "app": "bi-portal",
                "target_type": "document",
                "target_id": doc["id"],
                "action": "insert",
            },
            headers=headers,
        )
    ).json()
    assert app_only_check["mode"] == "app_only"
    assert app_only_check["user"] is None
    assert app_only_check["user_allowed"] is None
    assert app_only_check["app_allowed"] is True
    assert app_only_check["allowed"] is True

    app_only_inv = (
        await client.get(
            "/api/v1/pdp/data/user-permissions",
            params={"app_id": bi_app["id"]},
            headers=headers,
        )
    ).json()
    assert app_only_inv["mode"] == "app_only"
    assert app_only_inv["user"] is None
    app_doc_actions = app_only_inv["sources"][0]["resources"][0]["documents"][0]["allowed_actions"]
    assert sorted(app_doc_actions) == ["insert", "select"]

    # 5. Providing neither user nor app fails with 422
    neither = await client.get(
        "/api/v1/pdp/data/permissions",
        params={"target_type": "document", "target_id": doc["id"]},
        headers=headers,
    )
    assert neither.status_code == 422


async def test_global_data_actions_propagation_and_removal(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Baseline global actions are seeded
    initial_global = (await client.get("/api/v1/data/global-actions", headers=headers)).json()
    assert [a["name"] for a in initial_global] == [
        "delete",
        "insert",
        "manage",
        "select",
        "update",
    ]

    # Create two sources; src_b already has custom `download`
    src_a = (
        await client.post("/api/v1/data/sources", json={"name": "global_src_a"}, headers=headers)
    ).json()
    res_a = (
        await client.post(
            f"/api/v1/data/sources/{src_a['id']}/resources",
            json={"name": "bucket_a"},
            headers=headers,
        )
    ).json()
    await client.post(
        f"/api/v1/data/resources/{res_a['id']}/documents",
        json={"name": "file_a"},
        headers=headers,
    )
    src_b = (
        await client.post("/api/v1/data/sources", json={"name": "global_src_b"}, headers=headers)
    ).json()
    await client.post(
        f"/api/v1/data/sources/{src_b['id']}/actions",
        json={"name": "download"},
        headers=headers,
    )

    # Add system-wide action `download` -> propagates to src_a without colliding on src_b
    created_global = await client.post(
        "/api/v1/data/global-actions",
        json={"name": "download"},
        headers=headers,
    )
    assert created_global.status_code == 201
    global_download = created_global.json()
    assert global_download["name"] == "download"
    assert global_download["applied_sources_count"] == 1

    # Duplicate global action returns 409
    dup = await client.post(
        "/api/v1/data/global-actions",
        json={"name": "DOWNLOAD"},
        headers=headers,
    )
    assert dup.status_code == 409

    # New source created afterwards automatically inherits `download`
    src_c = (
        await client.post("/api/v1/data/sources", json={"name": "global_src_c"}, headers=headers)
    ).json()
    src_c_download = next(a for a in src_c["actions"] if a["name"] == "download")
    assert src_c_download["is_global"] is True

    # Verify all sources have `download` marked as global
    all_sources = (await client.get("/api/v1/data/sources", headers=headers)).json()
    for src in all_sources:
        matched = [a for a in src["actions"] if a["name"] == "download"]
        assert len(matched) == 1 and matched[0]["is_global"] is True

    # Delete global action `download` -> removed from global catalog AND all sources
    del_res = await client.delete(
        f"/api/v1/data/global-actions/{global_download['id']}",
        headers=headers,
    )
    assert del_res.status_code == 204

    sources_after = (await client.get("/api/v1/data/sources", headers=headers)).json()
    for src in sources_after:
        assert all(a["name"] != "download" for a in src["actions"])


async def test_global_actions_cannot_be_removed_from_single_source(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    src = (
        await client.post("/api/v1/data/sources", json={"name": "locked_src"}, headers=headers)
    ).json()
    select_action = next(a for a in src["actions"] if a["name"] == "select")
    custom = (
        await client.post(
            f"/api/v1/data/sources/{src['id']}/actions",
            json={"name": "mask_pii"},
            headers=headers,
        )
    ).json()

    blocked = await client.delete(
        f"/api/v1/data/sources/{src['id']}/actions/{select_action['id']}",
        headers=headers,
    )
    assert blocked.status_code == 409

    removed = await client.delete(
        f"/api/v1/data/sources/{src['id']}/actions/{custom['id']}",
        headers=headers,
    )
    assert removed.status_code == 204

    sources = (await client.get("/api/v1/data/sources", headers=headers)).json()
    names = {a["name"] for a in next(s for s in sources if s["id"] == src["id"])["actions"]}
    assert names == {"select", "insert", "update", "delete", "manage"}


async def test_sync_backfills_missing_global_actions(client: AsyncClient) -> None:
    settings = get_settings()
    login_res = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    src = (
        await client.post("/api/v1/data/sources", json={"name": "legacy_src"}, headers=headers)
    ).json()

    session_gen = app.dependency_overrides[get_db]()
    session = await anext(session_gen)
    try:
        # Simulate a legacy Source created before global actions existed
        await session.execute(
            delete(DataSourceAction).where(DataSourceAction.source_id == UUID(src["id"]))
        )
        await session.commit()

        assert await sync_global_data_actions(session, None) == 5
        assert await sync_global_data_actions(session, None) == 0
    finally:
        await session_gen.aclose()

    sources = (await client.get("/api/v1/data/sources", headers=headers)).json()
    actions = next(s for s in sources if s["id"] == src["id"])["actions"]
    assert {a["name"] for a in actions} == {"select", "insert", "update", "delete", "manage"}
    assert all(a["is_global"] for a in actions)
