"""Authentication and RBAC dependencies enforced across every protected API route (Q5)."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings, get_settings
from backend.app.core.db import get_db_session
from backend.app.core.security import (
    SecurityViolationError,
    hash_token,
    verify_access_token,
    verify_signed_session_token,
)
from backend.app.models import AuthSession, OrganizationMember, User, utc_now_iso

SESSION_COOKIE_NAME = "nexus_session"


class ApiErrorException(HTTPException):
    """HTTPException carrying a machine-readable error code for structured envelopes."""

    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.code = code


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str
    organization_id: str
    role: str
    session_id: str


def _extract_raw_token(
    authorization: str | None,
    cookie_token: str | None,
) -> str | None:
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
    if cookie_token and cookie_token.strip():
        return cookie_token.strip()
    return None


async def authenticate_raw_token(
    session: AsyncSession,
    raw_token: str | None,
    *,
    jwt_secret: str | None = None,
    override_org_id: str | None = None,
) -> Principal:
    if not raw_token:
        raise ApiErrorException(
            status.HTTP_401_UNAUTHORIZED,
            "unauthenticated",
            "Authentication required",
        )

    secret = jwt_secret if jwt_secret is not None else get_settings().jwt_secret

    if raw_token.startswith("nxjwt."):
        try:
            jwt_claims = verify_access_token(raw_token, secret=secret, expected_type="access")
        except SecurityViolationError as exc:
            err_str = str(exc)
            code = err_str if err_str in {"token_expired", "wrong_token_type"} else "invalid_token"
            raise ApiErrorException(status.HTTP_401_UNAUTHORIZED, code, err_str) from exc
        user_id = str(jwt_claims.get("sub", ""))
        org_id = str(jwt_claims.get("org", ""))
        session_id = str(jwt_claims.get("jti", "jwt"))
    else:
        try:
            claims = verify_signed_session_token(raw_token, secret=secret)
        except SecurityViolationError as exc:
            raise ApiErrorException(
                status.HTTP_401_UNAUTHORIZED,
                "invalid_token",
                str(exc),
            ) from exc

        session_id = str(claims.get("sid", ""))
        user_id = str(claims.get("uid", ""))
        org_id = str(claims.get("oid", ""))

        auth_row = await session.get(AuthSession, session_id)
        if (
            auth_row is None
            or auth_row.revoked
            or auth_row.token_hash != hash_token(raw_token)
            or auth_row.expires_at < utc_now_iso()
        ):
            raise ApiErrorException(
                status.HTTP_401_UNAUTHORIZED,
                "invalid_token",
                "Session is invalid or revoked",
            )

    user = await session.get(User, user_id)
    if user is None:
        raise ApiErrorException(
            status.HTTP_401_UNAUTHORIZED,
            "unauthenticated",
            "User no longer exists",
        )

    target_org_id = override_org_id.strip() if override_org_id else org_id
    mem_stmt = select(OrganizationMember).where(
        OrganizationMember.organization_id == target_org_id,
        OrganizationMember.user_id == user_id,
    )
    member = (await session.execute(mem_stmt)).scalar_one_or_none()
    if member is None:
        raise ApiErrorException(
            status.HTTP_403_FORBIDDEN,
            "forbidden",
            "User is not a member of this organization",
        )

    return Principal(
        user_id=user.id,
        email=user.email,
        organization_id=target_org_id,
        role=str(member.role),
        session_id=session_id,
    )


async def get_current_principal(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    authorization: str | None = Header(default=None),
    x_organization_id: str | None = Header(default=None, alias="X-Organization-Id"),
    nexus_session: str | None = Cookie(default=None),
) -> Principal:
    raw = _extract_raw_token(authorization, nexus_session)
    app_settings: Settings | None = getattr(request.app.state, "settings", None)
    secret = app_settings.jwt_secret if app_settings is not None else None
    return await authenticate_raw_token(
        session,
        raw,
        jwt_secret=secret,
        override_org_id=x_organization_id,
    )


def require_roles(
    *allowed_roles: str,
) -> Callable[[Principal], Coroutine[Any, Any, Principal]]:
    allowed = set(allowed_roles)

    async def _check(principal: Principal = Depends(get_current_principal)) -> Principal:
        if principal.role not in allowed:
            raise ApiErrorException(
                status.HTTP_403_FORBIDDEN,
                "forbidden",
                f"Role {principal.role!r} is not permitted; requires one of {sorted(allowed)}",
            )
        return principal

    return _check
