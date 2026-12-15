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


async def test_external_user_direct_data_grant_and_group_membership(client: AsyncClient) -> None:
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

    ext_user = "partner.alice@external.io"

    # 1. Create Group & add external user by free-text identifier
    grp = (
        await client.post("/api/v1/groups", json={"name": "partners"}, headers=headers)
    ).json()
    add_ext = await client.post(
        f"/api/v1/groups/{grp['id']}/members",
        json={"user": ext_user},
        headers=headers,
    )
    assert add_ext.status_code == 201
    members = add_ext.json()["members"]
    assert len(members) == 1
    assert members[0]["username"] == ext_user
    assert members[0]["is_external"] is True

    # Duplicate external member returns 409
    assert (
        await client.post(
            f"/api/v1/groups/{grp['id']}/members",
            json={"user": ext_user},
            headers=headers,
        )
    ).status_code == 409

    # 2. Bind Group to an APP Action -> external user is allowed via Group
    app_obj = (
        await client.post("/api/v1/apps", json={"name": "partner-portal"}, headers=headers)
    ).json()
    act_read = (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions",
            json={"name": "read"},
            headers=headers,
        )
    ).json()
    assert (
        await client.post(
            f"/api/v1/apps/{app_obj['id']}/actions/{act_read['id']}/groups",
            json={"group_id": grp["id"]},
            headers=headers,
        )
    ).status_code == 201

    app_pdp = await client.get(
        "/api/v1/pdp/permissions",
        params={"user": ext_user, "app_id": app_obj["id"]},
        headers=headers,
    )
    assert app_pdp.status_code == 200
    app_pdp_data = app_pdp.json()
    assert app_pdp_data["user"]["is_external"] is True
    assert [g["name"] for g in app_pdp_data["user"]["groups"]] == ["partners"]
    assert app_pdp_data["allowed_actions"] == ["read"]

    # 3. Direct Data Grant to external user (plus Group grant inheritance)
    src = (
        await client.post("/api/v1/data/sources", json={"name": "partner_db"}, headers=headers)
    ).json()
    res_tbl = (
        await client.post(
            f"/api/v1/data/sources/{src['id']}/resources",
            json={"name": "reports"},
            headers=headers,
        )
    ).json()
    actions_by_name = {a["name"]: a["id"] for a in src["actions"]}

    # Direct user grant to external user
    direct_grant = await client.post(
        "/api/v1/data/grants",
        json={
            "target_type": "source",
            "target_id": src["id"],
            "action_id": actions_by_name["select"],
            "subject_type": "user",
            "subject_id": ext_user,
        },
        headers=headers,
    )
    assert direct_grant.status_code == 201
    grant_data = direct_grant.json()
    assert grant_data["subject_label"] == ext_user
    assert grant_data["subject_is_external"] is True

    # Group grant on resource
    assert (
        await client.post(
            "/api/v1/data/grants",
            json={
                "target_type": "resource",
                "target_id": res_tbl["id"],
                "action_id": actions_by_name["insert"],
                "subject_type": "group",
                "subject_id": grp["id"],
            },
            headers=headers,
        )
    ).status_code == 201

    # PDP data check on resource: gets select (inherited direct) + insert (via group)
    data_pdp = await client.get(
        "/api/v1/pdp/data/permissions",
        params={"target_type": "resource", "target_id": res_tbl["id"], "user": ext_user},
        headers=headers,
    )
    assert data_pdp.status_code == 200
    assert sorted(data_pdp.json()["allowed_actions"]) == ["insert", "select"]

    # PDP data inventory lists both actions for external user
    inv = await client.get(
        "/api/v1/pdp/data/user-permissions",
        params={"user": ext_user},
        headers=headers,
    )
    assert inv.status_code == 200
    inv_res = inv.json()["sources"][0]["resources"][0]
    assert sorted(inv_res["allowed_actions"]) == ["insert", "select"]

    # 4. Remove external member from Group & revoke direct grant
    rm_ext = await client.delete(
        f"/api/v1/groups/{grp['id']}/members",
        params={"user": ext_user},
        headers=headers,
    )
    assert rm_ext.status_code == 204
    assert (
        await client.delete(f"/api/v1/data/grants/{grant_data['id']}", headers=headers)
    ).status_code == 204

    after_pdp = await client.get(
        "/api/v1/pdp/data/permissions",
        params={"target_type": "resource", "target_id": res_tbl["id"], "user": ext_user},
        headers=headers,
    )
    assert after_pdp.status_code == 200
    assert after_pdp.json()["allowed_actions"] == []
