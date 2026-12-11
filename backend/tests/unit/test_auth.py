import base64
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from httpx import ASGITransport, AsyncClient
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from app.core import auth
from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.services.vector_store import vector_store

_TEST_SUPABASE_URL = "https://example-project.supabase.co"
_TEST_JWT_SECRET = "super-secret-hs256-signing-key-at-least-32-bytes"


@pytest.fixture(autouse=True)
def _reset_auth_cache():
    auth.clear_jwks_cache()
    yield
    auth.clear_jwks_cache()


def _make_claims(
    sub: str | None = "user-123",
    email: str | None = "alice@example.com",
    aud: str = "authenticated",
    iss: str = f"{_TEST_SUPABASE_URL}/auth/v1",
    exp_offset: int = 3600,
) -> dict:
    claims: dict = {
        "aud": aud,
        "iss": iss,
        "exp": int(time.time()) + exp_offset,
        "role": "authenticated",
    }
    if sub is not None:
        claims["sub"] = sub
    if email is not None:
        claims["email"] = email
    return claims


@pytest.mark.asyncio
async def test_protected_routes_require_bearer_token():
    pool_id = uuid4()
    candidate_id = uuid4()
    eval_id = uuid4()

    protected_requests = [
        ("GET", "/api/v1/pools/"),
        ("POST", "/api/v1/pools/"),
        ("POST", "/api/v1/pools/seed-sample"),
        ("GET", f"/api/v1/pools/{pool_id}"),
        ("GET", f"/api/v1/pools/{pool_id}/candidates"),
        ("DELETE", f"/api/v1/pools/{pool_id}"),
        ("POST", f"/api/v1/resumes/{pool_id}/upload"),
        ("GET", f"/api/v1/resumes/{candidate_id}/file"),
        ("POST", f"/api/v1/pools/{pool_id}/search"),
        ("POST", f"/api/v1/pools/{pool_id}/evaluate/stream"),
        ("GET", f"/api/v1/pools/{pool_id}/evaluations"),
        ("GET", f"/api/v1/pools/{pool_id}/evaluations/{eval_id}"),
    ]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        for method, path in protected_requests:
            res = await ac.request(method, path)
            assert res.status_code == 401, f"{method} {path} returned {res.status_code}"
            assert res.headers.get("www-authenticate") == "Bearer"

        # Malformed / non-Bearer headers also return 401
        bad_auth_res = await ac.get(
            "/api/v1/pools/", headers={"Authorization": "Basic dXNlcjpwYXNz"}
        )
        assert bad_auth_res.status_code == 401
        assert bad_auth_res.headers.get("www-authenticate") == "Bearer"

        malformed_res = await ac.get(
            "/api/v1/pools/", headers={"Authorization": "Bearer not-a-jwt"}
        )
        assert malformed_res.status_code == 401
        assert malformed_res.headers.get("www-authenticate") == "Bearer"


@pytest.mark.asyncio
async def test_duplicate_unversioned_root_routes_removed():
    candidate_id = uuid4()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res_pools = await ac.get("/pools/")
        res_resume = await ac.get(f"/resumes/{candidate_id}/file")
    assert res_pools.status_code == 404
    assert res_resume.status_code == 404


@pytest.mark.asyncio
async def test_public_endpoints_and_debug_root_behavior(monkeypatch: pytest.MonkeyPatch):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        for path in ("/health", "/api/v1/health"):
            res = await ac.get(path)
            assert res.status_code == 200
            body = res.json()
            assert body["status"] == "healthy"
            assert "environment" not in body

        monkeypatch.setattr(settings, "DEBUG", False)
        root_prod = await ac.get("/")
        assert root_prod.status_code == 200
        assert "documentation" not in root_prod.json()

        monkeypatch.setattr(settings, "DEBUG", True)
        root_dev = await ac.get("/")
        assert root_dev.status_code == 200
        assert root_dev.json()["documentation"] == "/docs"


@pytest.mark.asyncio
async def test_fail_closed_when_auth_unconfigured(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", "")
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", "")

    token = jwt.encode(_make_claims(), _TEST_JWT_SECRET, algorithm="HS256")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res = await ac.get("/api/v1/pools/", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401
    assert res.headers.get("www-authenticate") == "Bearer"


@pytest.mark.asyncio
async def test_hs256_verification_and_claim_validation(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", _TEST_SUPABASE_URL)
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", _TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "AUTH_ALLOWED_EMAILS", [])

    async def _dummy_db():
        yield object()

    app.dependency_overrides[get_db] = _dummy_db
    monkeypatch.setattr(vector_store, "list_pools", AsyncMock(return_value=[]))

    try:
        valid_token = jwt.encode(_make_claims(), _TEST_JWT_SECRET, algorithm="HS256")
        expired_token = jwt.encode(
            _make_claims(exp_offset=-60), _TEST_JWT_SECRET, algorithm="HS256"
        )
        wrong_aud = jwt.encode(_make_claims(aud="anon"), _TEST_JWT_SECRET, algorithm="HS256")
        wrong_iss = jwt.encode(
            _make_claims(iss="https://evil.example.com/auth/v1"),
            _TEST_JWT_SECRET,
            algorithm="HS256",
        )
        missing_sub = jwt.encode(_make_claims(sub=None), _TEST_JWT_SECRET, algorithm="HS256")
        empty_sub = jwt.encode(_make_claims(sub="   "), _TEST_JWT_SECRET, algorithm="HS256")
        alg_none = jwt.encode(_make_claims(), None, algorithm="none")

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            ok_res = await ac.get(
                "/api/v1/pools/",
                headers={"Authorization": f"Bearer {valid_token}"},
            )
            assert ok_res.status_code == 200
            assert ok_res.json() == []

            bad_tokens = (expired_token, wrong_aud, wrong_iss, missing_sub, empty_sub, alg_none)
            for bad_token in bad_tokens:
                res = await ac.get(
                    "/api/v1/pools/",
                    headers={"Authorization": f"Bearer {bad_token}"},
                )
                assert res.status_code == 401
                assert res.headers.get("www-authenticate") == "Bearer"

            # Algorithm confusion: HS256 rejected when SUPABASE_JWT_SECRET is unset
            monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", "")
            conf_res = await ac.get(
                "/api/v1/pools/",
                headers={"Authorization": f"Bearer {valid_token}"},
            )
            assert conf_res.status_code == 401
            assert conf_res.headers.get("www-authenticate") == "Bearer"
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_jwks_es256_rs256_and_key_rotation(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", _TEST_SUPABASE_URL)
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", "")
    monkeypatch.setattr(settings, "AUTH_ALLOWED_EMAILS", [])

    ec_private = ec.generate_private_key(ec.SECP256R1())
    ec_jwk = json.loads(ECAlgorithm.to_jwk(ec_private.public_key()))
    ec_jwk["kid"] = "ec-key-1"
    ec_jwk["alg"] = "ES256"
    ec_jwk["use"] = "sig"

    rsa_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_jwk = json.loads(RSAAlgorithm.to_jwk(rsa_private.public_key()))
    rsa_jwk["kid"] = "rsa-key-1"
    rsa_jwk["alg"] = "RS256"
    rsa_jwk["use"] = "sig"

    ec_rotated = ec.generate_private_key(ec.SECP256R1())
    ec_rotated_jwk = json.loads(ECAlgorithm.to_jwk(ec_rotated.public_key()))
    ec_rotated_jwk["kid"] = "ec-key-2"
    ec_rotated_jwk["alg"] = "ES256"
    ec_rotated_jwk["use"] = "sig"

    jwks_state = {"keys": [ec_jwk, rsa_jwk]}
    fetch_count = {"n": 0}

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str):
            assert url == f"{_TEST_SUPABASE_URL}/auth/v1/.well-known/jwks.json"
            fetch_count["n"] += 1
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"keys": list(jwks_state["keys"])},
            )

    monkeypatch.setattr(auth.httpx, "AsyncClient", _FakeAsyncClient)

    es_token = jwt.encode(
        _make_claims(sub="es-user"),
        ec_private,
        algorithm="ES256",
        headers={"kid": "ec-key-1"},
    )
    rs_token = jwt.encode(
        _make_claims(sub="rs-user"),
        rsa_private,
        algorithm="RS256",
        headers={"kid": "rsa-key-1"},
    )

    user_es = await auth.verify_supabase_jwt(es_token)
    assert user_es.id == "es-user"
    assert fetch_count["n"] == 1

    # Second call uses cached JWKS without another HTTP fetch
    user_rs = await auth.verify_supabase_jwt(rs_token)
    assert user_rs.id == "rs-user"
    assert fetch_count["n"] == 1

    # Rotate keys on server and verify unknown kid triggers a single refresh
    jwks_state["keys"] = [ec_jwk, rsa_jwk, ec_rotated_jwk]
    rotated_token = jwt.encode(
        _make_claims(sub="rotated-user"),
        ec_rotated,
        algorithm="ES256",
        headers={"kid": "ec-key-2"},
    )
    user_rotated = await auth.verify_supabase_jwt(rotated_token)
    assert user_rotated.id == "rotated-user"
    assert fetch_count["n"] == 2

    # Unknown kid even after refresh must reject with 401
    unknown_kid_token = jwt.encode(
        _make_claims(sub="unknown-kid"),
        ec_rotated,
        algorithm="ES256",
        headers={"kid": "nonexistent-kid"},
    )
    with pytest.raises(auth.HTTPException) as exc_info:
        await auth.verify_supabase_jwt(unknown_kid_token)
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_algorithm_confusion_attacks(monkeypatch: pytest.MonkeyPatch):
    rsa_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_public_pem = rsa_private.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    # 1. RS256 token sent when only HS256 secret is configured -> 401
    monkeypatch.setattr(settings, "SUPABASE_URL", "")
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", _TEST_JWT_SECRET)
    rs_token = jwt.encode(
        _make_claims(sub="rs-confusion"),
        rsa_private,
        algorithm="RS256",
        headers={"kid": "rsa-key-1"},
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res_rs = await ac.get("/api/v1/pools/", headers={"Authorization": f"Bearer {rs_token}"})
    assert res_rs.status_code == 401
    assert res_rs.headers.get("www-authenticate") == "Bearer"

    # 2. HS256 token signed using RSA public key PEM when only SUPABASE_URL is set -> 401
    # Craft raw HS256 JWT via stdlib hmac so PyJWT's encode-side PEM guard isn't bypassed-required
    monkeypatch.setattr(settings, "SUPABASE_URL", _TEST_SUPABASE_URL)
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", "")

    def _b64url(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    header_b64 = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    payload_b64 = _b64url(
        json.dumps(_make_claims(sub="pem-confusion")).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig_b64 = _b64url(hmac.new(rsa_public_pem, signing_input, hashlib.sha256).digest())
    hs_with_pub_pem = f"{header_b64}.{payload_b64}.{sig_b64}"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res_hs = await ac.get(
            "/api/v1/pools/",
            headers={"Authorization": f"Bearer {hs_with_pub_pem}"},
        )
    assert res_hs.status_code == 401
    assert res_hs.headers.get("www-authenticate") == "Bearer"


@pytest.mark.asyncio
async def test_auth_allowed_emails_allowlist(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", _TEST_SUPABASE_URL)
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", _TEST_JWT_SECRET)
    monkeypatch.setattr(settings, "AUTH_ALLOWED_EMAILS", ["allowed@example.com"])

    async def _dummy_db():
        yield object()

    app.dependency_overrides[get_db] = _dummy_db
    monkeypatch.setattr(vector_store, "list_pools", AsyncMock(return_value=[]))

    allowed_token = jwt.encode(
        _make_claims(sub="u-1", email="Allowed@Example.com"),
        _TEST_JWT_SECRET,
        algorithm="HS256",
    )
    blocked_token = jwt.encode(
        _make_claims(sub="u-2", email="intruder@example.com"),
        _TEST_JWT_SECRET,
        algorithm="HS256",
    )
    no_email_token = jwt.encode(
        _make_claims(sub="u-3", email=None),
        _TEST_JWT_SECRET,
        algorithm="HS256",
    )

    try:
        user = await auth.verify_supabase_jwt(allowed_token)
        assert user.id == "u-1"
        assert user.email == "Allowed@Example.com"

        for token in (blocked_token, no_email_token):
            with pytest.raises(auth.HTTPException) as exc_info:
                await auth.verify_supabase_jwt(token)
            assert exc_info.value.status_code == 403

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            ok_res = await ac.get(
                "/api/v1/pools/",
                headers={"Authorization": f"Bearer {allowed_token}"},
            )
            assert ok_res.status_code == 200
            assert ok_res.json() == []

            for bad_token in (blocked_token, no_email_token):
                res = await ac.get(
                    "/api/v1/pools/",
                    headers={"Authorization": f"Bearer {bad_token}"},
                )
                assert res.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
