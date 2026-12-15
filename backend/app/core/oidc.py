"""Minimal OpenID Connect client (Authorization Code flow with PKCE)."""

import base64
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import Settings

DISCOVERY_CACHE_SECONDS = 300
HTTP_TIMEOUT_SECONDS = 10.0

# Only asymmetric signatures are accepted for ID tokens
ALLOWED_ID_TOKEN_ALGORITHMS = (
    "RS256",
    "RS384",
    "RS512",
    "PS256",
    "PS384",
    "PS512",
    "ES256",
    "ES384",
    "ES512",
)

_metadata_cache: dict[str, tuple[float, dict[str, Any]]] = {}


class OIDCError(Exception):
    """Raised when the SSO handshake with the identity provider fails."""


async def _get_json(url: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.get(url)
    if response.status_code != 200:
        raise OIDCError(f"Identity provider returned HTTP {response.status_code} for {url}")
    return response.json()


async def _post_form(url: str, data: dict[str, str]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        response = await client.post(url, data=data, headers={"Accept": "application/json"})
    if response.status_code != 200:
        raise OIDCError(f"Token exchange failed with HTTP {response.status_code}")
    return response.json()


def is_configured(settings: Settings) -> bool:
    return bool(settings.sso_enabled and settings.oidc_issuer and settings.oidc_client_id)


async def get_provider_metadata(settings: Settings) -> dict[str, Any]:
    issuer = settings.oidc_issuer.rstrip("/")
    cached = _metadata_cache.get(issuer)
    if cached is not None and time.monotonic() - cached[0] < DISCOVERY_CACHE_SECONDS:
        return cached[1]
    try:
        metadata = await _get_json(f"{issuer}/.well-known/openid-configuration")
    except httpx.HTTPError as exc:
        raise OIDCError(f"Cannot reach identity provider: {exc}") from exc
    _metadata_cache[issuer] = (time.monotonic(), metadata)
    return metadata


def new_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorization_url(
    settings: Settings,
    metadata: dict[str, Any],
    state: str,
    nonce: str,
    code_challenge: str,
) -> str:
    params = {
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": settings.oidc_redirect_uri,
        "scope": settings.oidc_scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{metadata['authorization_endpoint']}?{urlencode(params)}"


async def exchange_code_for_claims(
    settings: Settings,
    metadata: dict[str, Any],
    code: str,
    code_verifier: str,
    nonce: str,
) -> dict[str, Any]:
    """Redeem the authorization code and return the verified ID token claims."""
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.oidc_redirect_uri,
        "client_id": settings.oidc_client_id,
        "code_verifier": code_verifier,
    }
    if settings.oidc_client_secret:
        form["client_secret"] = settings.oidc_client_secret
    try:
        tokens = await _post_form(metadata["token_endpoint"], form)
        jwks = await _get_json(metadata["jwks_uri"])
    except httpx.HTTPError as exc:
        raise OIDCError(f"Cannot reach identity provider: {exc}") from exc

    id_token = tokens.get("id_token")
    if not isinstance(id_token, str):
        raise OIDCError("Identity provider did not return an ID token")

    try:
        header = jwt.get_unverified_header(id_token)
        signing_key = next(
            (k for k in jwt.PyJWKSet.from_dict(jwks).keys if k.key_id == header.get("kid")),
            None,
        )
        if signing_key is None:
            raise OIDCError("ID token signing key not found in provider JWKS")
        claims = jwt.decode(
            id_token,
            key=signing_key.key,
            algorithms=list(ALLOWED_ID_TOKEN_ALGORITHMS),
            audience=settings.oidc_client_id,
            issuer=metadata["issuer"],
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise OIDCError(f"Invalid ID token: {exc}") from exc

    if claims.get("nonce") != nonce:
        raise OIDCError("ID token nonce mismatch")
    return claims
