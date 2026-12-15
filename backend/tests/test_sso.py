from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import oidc
from app.core.config import get_settings
from app.db.base import Base
from app.db.seed import seed_default_user
from app.db.session import get_db
from app.main import app

ISSUER = "https://idp.example.com/realms/pdp"
CLIENT_ID = "pdp-console"
KID = "test-key"

_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_public_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(_private_key.public_key(), as_dict=True)

METADATA = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/protocol/openid-connect/auth",
    "token_endpoint": f"{ISSUER}/protocol/openid-connect/token",
    "jwks_uri": f"{ISSUER}/protocol/openid-connect/certs",
}


class FakeIdP:
    """Stands in for the identity provider's discovery, JWKS and token endpoints."""

    def __init__(self) -> None:
        self.claims: dict[str, Any] = {}
        self.client: AsyncClient | None = None

    async def get_json(self, url: str) -> dict[str, Any]:
        if url.endswith("/.well-known/openid-configuration"):
            return METADATA
        if url == METADATA["jwks_uri"]:
            return {"keys": [{**_public_jwk, "kid": KID, "alg": "RS256", "use": "sig"}]}
        raise AssertionError(f"unexpected GET {url}")

    async def post_form(self, url: str, data: dict[str, str]) -> dict[str, Any]:
        assert url == METADATA["token_endpoint"]
        assert data["code"] == "auth-code" and data["code_verifier"]
        now = datetime.now(UTC)
        claims = {"iss": ISSUER, "aud": CLIENT_ID, "iat": now, "exp": now + timedelta(minutes=5)}
        if "nonce" not in self.claims and self.client is not None:
            # Echo the nonce the browser was sent off with, like a real IdP does
            state_cookie = self.client.cookies.get("pdp_sso_state")
            claims["nonce"] = jwt.decode(state_cookie, options={"verify_signature": False})["nonce"]
        id_token = jwt.encode(
            claims | self.claims,
            _private_key,
            algorithm="RS256",
            headers={"kid": KID},
        )
        return {"id_token": id_token, "access_token": "unused"}


@pytest.fixture
def idp(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeIdP]:
    fake = FakeIdP()
    fake.client = client
    settings = get_settings()
    monkeypatch.setattr(settings, "sso_enabled", True)
    monkeypatch.setattr(settings, "oidc_issuer", ISSUER)
    monkeypatch.setattr(settings, "oidc_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "sso_provider_name", "Example IdP")
    monkeypatch.setattr(oidc, "_get_json", fake.get_json)
    monkeypatch.setattr(oidc, "_post_form", fake.post_form)
    oidc._metadata_cache.clear()
    yield fake
    oidc._metadata_cache.clear()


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


async def _sso_round_trip(client: AsyncClient, state_override: str | None = None) -> str:
    """Run login -> callback and return the frontend redirect fragment."""
    login = await client.get("/api/v1/auth/sso/login")
    assert login.status_code == 302
    auth_url = urlparse(login.headers["location"])
    assert auth_url.path.endswith("/protocol/openid-connect/auth")
    params = parse_qs(auth_url.query)
    assert params["client_id"] == [CLIENT_ID]
    assert params["code_challenge_method"] == ["S256"]

    callback = await client.get(
        "/api/v1/auth/sso/callback",
        params={"code": "auth-code", "state": state_override or params["state"][0]},
    )
    assert callback.status_code == 302
    return urlparse(callback.headers["location"]).fragment


async def test_providers_reflect_sso_configuration(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "sso_enabled", False)
    monkeypatch.setattr(get_settings(), "sso_provider_name", "SSO")
    disabled = (await client.get("/api/v1/auth/providers")).json()
    assert disabled == {"password": True, "sso": False, "sso_provider_name": "SSO"}


async def test_sso_first_login_creates_user_and_reuses_it(
    client: AsyncClient, idp: FakeIdP
) -> None:
    assert (await client.get("/api/v1/auth/providers")).json()["sso"] is True

    idp.claims = {"sub": "idp-user-1", "preferred_username": "sso_alice"}

    fragment = await _sso_round_trip(client)
    assert fragment.startswith("sso_token=")
    token = unquote(fragment.removeprefix("sso_token="))

    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
    assert me["username"] == "sso_alice"
    assert me["sso_linked"] is True
    assert me["is_admin"] is False

    # Second login with the same identity reuses the same account
    fragment_again = await _sso_round_trip(client)
    token_again = unquote(fragment_again.removeprefix("sso_token="))
    me_again = (
        await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_again}"})
    ).json()
    assert me_again["id"] == me["id"]

    # SSO-only account cannot use password login
    password_login = await client.post(
        "/api/v1/auth/login", json={"username": "sso_alice", "password": "anything"}
    )
    assert password_login.status_code == 401


async def test_sso_links_existing_local_account(client: AsyncClient, idp: FakeIdP) -> None:
    settings = get_settings()
    admin_login = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    admin_h = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
    bob = (
        await client.post(
            "/api/v1/users", json={"username": "bob", "password": "bob-pass"}, headers=admin_h
        )
    ).json()
    assert bob["sso_linked"] is False

    idp.claims = {"sub": "idp-bob", "preferred_username": "bob"}
    fragment = await _sso_round_trip(client)
    token = unquote(fragment.removeprefix("sso_token="))
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
    assert me["id"] == bob["id"]
    assert me["sso_linked"] is True

    # Password login keeps working for the linked local account
    assert (
        await client.post("/api/v1/auth/login", json={"username": "bob", "password": "bob-pass"})
    ).status_code == 200


async def test_sso_rejects_bad_state_and_nonce(client: AsyncClient, idp: FakeIdP) -> None:
    idp.claims = {"sub": "idp-eve", "preferred_username": "eve", "nonce": "wrong-nonce"}

    fragment = await _sso_round_trip(client, state_override="forged-state")
    assert fragment.startswith("sso_error=")
    assert "state mismatch" in unquote(fragment)

    fragment = await _sso_round_trip(client)
    assert fragment.startswith("sso_error=")
    assert "nonce mismatch" in unquote(fragment)

    # Failed handshakes never provision an account
    admin_login = await client.post(
        "/api/v1/auth/login",
        json={
            "username": get_settings().default_admin_username,
            "password": get_settings().default_admin_password,
        },
    )
    admin_h = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
    users = (await client.get("/api/v1/users", headers=admin_h)).json()
    assert [u["username"] for u in users] == [get_settings().default_admin_username]


async def test_passwordless_user_is_claimed_by_first_sso_login(
    client: AsyncClient, idp: FakeIdP
) -> None:
    settings = get_settings()
    admin_login = await client.post(
        "/api/v1/auth/login",
        json={
            "username": settings.default_admin_username,
            "password": settings.default_admin_password,
        },
    )
    admin_h = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

    # Admin pre-provisions an SSO-only account (no password)
    carol = await client.post("/api/v1/users", json={"username": "carol"}, headers=admin_h)
    assert carol.status_code == 201
    carol = carol.json()
    assert carol["has_password"] is False and carol["sso_linked"] is False

    # Too-short passwords are still rejected when one is given
    short = await client.post(
        "/api/v1/users", json={"username": "dave", "password": "abc"}, headers=admin_h
    )
    assert short.status_code == 422

    # No password means password login is impossible
    assert (
        await client.post("/api/v1/auth/login", json={"username": "carol", "password": "x"})
    ).status_code == 401

    # First SSO login lands on the pre-provisioned account
    idp.claims = {"sub": "idp-carol", "preferred_username": "carol"}
    fragment = await _sso_round_trip(client)
    token = unquote(fragment.removeprefix("sso_token="))
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})).json()
    assert me["id"] == carol["id"]
    assert me["sso_linked"] is True and me["has_password"] is False
