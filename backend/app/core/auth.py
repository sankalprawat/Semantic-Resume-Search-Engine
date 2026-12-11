import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings

logger = logging.getLogger(__name__)

_ASYMMETRIC_ALGS = frozenset({"ES256", "RS256"})
_SYMMETRIC_ALGS = frozenset({"HS256"})
_JWKS_TTL_SECONDS = 300.0
_JWKS_FORCE_REFRESH_COOLDOWN = 5.0
_JWKS_HTTP_TIMEOUT_SECONDS = 5.0

_bearer_scheme = HTTPBearer(auto_error=False)
_jwks_lock = asyncio.Lock()
_jwks_cache: dict[str, tuple[jwt.PyJWKSet, float, float]] = {}


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified Supabase Auth user extracted from a validated JWT."""

    id: str
    email: str | None = None
    role: str | None = None


def clear_jwks_cache() -> None:
    """Clear the cached JWKS key sets (primarily for unit tests)."""
    _jwks_cache.clear()


def _unauthorized(detail: str = "Invalid or missing authentication credentials") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _fetch_jwks(jwks_url: str) -> jwt.PyJWKSet:
    async with httpx.AsyncClient(timeout=_JWKS_HTTP_TIMEOUT_SECONDS) as client:
        response = await client.get(jwks_url)
        response.raise_for_status()
        data = response.json()
    return jwt.PyJWKSet.from_dict(data)


async def _get_jwks(jwks_url: str, force_refresh: bool = False) -> jwt.PyJWKSet:
    now = time.monotonic()
    async with _jwks_lock:
        cached = _jwks_cache.get(jwks_url)
        if cached is not None:
            jwk_set, fetched_at, last_force_refresh_at = cached
            if not force_refresh and (now - fetched_at) < _JWKS_TTL_SECONDS:
                return jwk_set
            if force_refresh and (now - last_force_refresh_at) < _JWKS_FORCE_REFRESH_COOLDOWN:
                return jwk_set
            prev_force_refresh = last_force_refresh_at
        else:
            prev_force_refresh = 0.0

        jwk_set = await _fetch_jwks(jwks_url)
        new_force_ts = now if force_refresh else prev_force_refresh
        _jwks_cache[jwks_url] = (jwk_set, now, new_force_ts)
        return jwk_set


def _select_jwk(jwk_set: jwt.PyJWKSet, kid: str | None) -> jwt.PyJWK | None:
    if kid:
        for jwk in jwk_set.keys:
            if jwk.key_id == kid:
                return jwk
        return None
    if len(jwk_set.keys) == 1:
        return jwk_set.keys[0]
    return None


def _normalize_allowed_emails(raw_allowed: list[str] | str) -> list[str]:
    if not raw_allowed:
        return []
    if isinstance(raw_allowed, str):
        return [email.strip().lower() for email in raw_allowed.split(",") if email.strip()]
    return [
        email.strip().lower()
        for email in raw_allowed
        if isinstance(email, str) and email.strip()
    ]


async def verify_supabase_jwt(token: str) -> AuthenticatedUser:
    """
    Verify a Supabase Auth JWT using JWKS-first (ES256/RS256) with optional HS256 fallback.
    Fails closed when auth settings are unconfigured or when any claim/signature check fails.
    """
    supabase_url = settings.SUPABASE_URL.strip().rstrip("/")
    jwt_secret = settings.SUPABASE_JWT_SECRET.strip()

    if not supabase_url and not jwt_secret:
        logger.warning(
            "Rejecting protected request: neither SUPABASE_URL nor SUPABASE_JWT_SECRET is set"
        )
        raise _unauthorized("Authentication is not configured")

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        logger.warning("Failed to parse JWT header: %s", type(exc).__name__)
        raise _unauthorized() from exc

    alg = header.get("alg")
    if not isinstance(alg, str):
        raise _unauthorized()

    issuer = f"{supabase_url}/auth/v1" if supabase_url else None

    if alg in _ASYMMETRIC_ALGS:
        if not supabase_url:
            raise _unauthorized()

        jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
        raw_kid = header.get("kid")
        kid = raw_kid if isinstance(raw_kid, str) and raw_kid else None

        try:
            jwk_set = await _get_jwks(jwks_url, force_refresh=False)
            signing_key = _select_jwk(jwk_set, kid)
            if signing_key is None and kid is not None:
                jwk_set = await _get_jwks(jwks_url, force_refresh=True)
                signing_key = _select_jwk(jwk_set, kid)
        except (httpx.HTTPError, ValueError, jwt.PyJWTError) as exc:
            logger.warning("JWKS lookup failed: %s", type(exc).__name__)
            raise _unauthorized() from exc

        if signing_key is None:
            raise _unauthorized()

        try:
            payload = jwt.decode(
                token,
                key=signing_key.key,
                algorithms=[alg],
                audience="authenticated",
                issuer=issuer,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
        except jwt.PyJWTError as exc:
            logger.warning("Asymmetric JWT verification failed: %s", type(exc).__name__)
            raise _unauthorized() from exc

    elif alg in _SYMMETRIC_ALGS:
        if not jwt_secret:
            raise _unauthorized()

        required_claims = ["exp", "sub", "aud"]
        decode_kwargs: dict[str, Any] = {
            "algorithms": ["HS256"],
            "audience": "authenticated",
        }
        if issuer:
            required_claims.append("iss")
            decode_kwargs["issuer"] = issuer
        decode_kwargs["options"] = {"require": required_claims}

        try:
            payload = jwt.decode(token, key=jwt_secret, **decode_kwargs)
        except jwt.PyJWTError as exc:
            logger.warning("Symmetric JWT verification failed: %s", type(exc).__name__)
            raise _unauthorized() from exc
    else:
        raise _unauthorized()

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise _unauthorized()

    raw_email = payload.get("email")
    email = raw_email.strip() if isinstance(raw_email, str) and raw_email.strip() else None

    raw_role = payload.get("role")
    role = raw_role.strip() if isinstance(raw_role, str) and raw_role.strip() else None

    allowed_emails = _normalize_allowed_emails(settings.AUTH_ALLOWED_EMAILS)
    if allowed_emails:
        if not email or email.lower() not in allowed_emails:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User is not authorized to access this workspace",
            )

    return AuthenticatedUser(id=sub.strip(), email=email, role=role)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    """FastAPI dependency enforcing Bearer JWT authentication on protected routes."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials
    ):
        raise _unauthorized()

    return await verify_supabase_jwt(credentials.credentials)
