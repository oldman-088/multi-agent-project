"""Authentication, first-run owner setup, multi-org onboarding, and RBAC membership routes."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import (
    SESSION_COOKIE_NAME,
    Principal,
    get_current_principal,
    require_roles,
)
from backend.app.core.config import get_settings
from backend.app.core.db import get_db_session
from backend.app.core.security import (
    SecurityViolationError,
    hash_password,
    hash_token,
    sanitize_untrusted_content,
    sign_session_token,
    verify_password,
)
from backend.app.models import (
    Agent,
    AgentVersion,
    AuditLog,
    AuthSession,
    Conversation,
    Organization,
    OrganizationMember,
    ProviderConnection,
    User,
    new_id,
    utc_now_iso,
)

router = APIRouter(tags=["auth"])


class SetupOwnerRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=255)
    display_name: str | None = Field(default=None, max_length=200)
    locale: str = Field(default="ar", max_length=16)
    organization_name: str = Field(default="Nexus Workspace", max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class RegisterOrgRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=255)
    organization_name: str = Field(min_length=1, max_length=200)


class AddMemberRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    display_name: str | None = Field(default=None, max_length=200)
    password: str = Field(min_length=8, max_length=255)
    role: str = Field(pattern=r"^(owner|admin|member|viewer)$")


def _set_session_cookie(response: Response, token: str) -> None:
    # The Secure flag is only set in production so cookies travel over HTTPS
    # there, while local development (HTTP) keeps working without it.
    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=86_400,
        secure=settings.env == "production",
    )


async def _issue_session(
    session: AsyncSession,
    user: User,
    organization_id: str,
    *,
    secret: str | None = None,
) -> str:
    session_id = new_id("ses")
    raw_token = sign_session_token(
        session_id, user.id, organization_id, ttl_seconds=86_400, secret=secret
    )
    expires_at = (datetime.now(UTC) + timedelta(days=1)).isoformat().replace("+00:00", "Z")
    session.add(
        AuthSession(
            id=session_id,
            organization_id=organization_id,
            user_id=user.id,
            token_hash=hash_token(raw_token),
            revoked=False,
            expires_at=expires_at,
            created_at=utc_now_iso(),
        )
    )
    return raw_token


async def _bootstrap_org_defaults(session: AsyncSession, org_id: str) -> None:
    now = utc_now_iso()
    local_conn = ProviderConnection(
        id=new_id("conn"),
        organization_id=org_id,
        name="Local Ollama",
        kind="local",
        provider_instance="qwen2.5-coder:7b",
        enabled=True,
        config_json=json.dumps({"base_url": get_settings().ollama_base_url}),
        created_at=now,
    )
    api_conn = ProviderConnection(
        id=new_id("conn"),
        organization_id=org_id,
        name="OpenAI-Compatible (Disabled by default)",
        kind="api",
        provider_instance="gpt-4o-mini",
        enabled=False,
        config_json=json.dumps({"base_url": "https://api.example.invalid/v1"}),
        created_at=now,
    )
    session.add_all([local_conn, api_conn])
    await session.flush()

    default_agent = Agent(
        id=new_id("agent"),
        organization_id=org_id,
        name="Nexus Assistant",
        goal="Assist the owner across local and browser-session workflows.",
        description="Default built-in ReAct assistant",
        runtime="native",
        connection_id=local_conn.id,
        current_version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(default_agent)
    await session.flush()

    session.add(
        AgentVersion(
            id=new_id("aver"),
            organization_id=org_id,
            agent_id=default_agent.id,
            version=1,
            config_json=json.dumps(
                {
                    "name": default_agent.name,
                    "goal": default_agent.goal,
                    "runtime": default_agent.runtime,
                    "connection_id": default_agent.connection_id,
                }
            ),
            created_at=now,
        )
    )
    session.add(
        Conversation(
            id=new_id("conv"),
            organization_id=org_id,
            agent_id=default_agent.id,
            title="General Chat",
            created_at=now,
        )
    )


@router.get("/api/auth/status")
async def auth_status(session: AsyncSession = Depends(get_db_session)) -> dict[str, bool]:
    count_res = await session.execute(select(func.count(User.id)))
    total_users = int(count_res.scalar_one())
    return {"initialized": total_users > 0}


@router.post("/api/auth/setup", status_code=status.HTTP_201_CREATED)
async def setup_owner(
    body: SetupOwnerRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    count_res = await session.execute(select(func.count(User.id)))
    if int(count_res.scalar_one()) > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Owner account has already been initialized",
        )

    email = sanitize_untrusted_content(body.email.strip().lower(), max_length=255)
    if "@" not in email:
        raise HTTPException(status_code=422, detail="Invalid email address")
    try:
        pwd_hash = hash_password(body.password)
    except SecurityViolationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    app_settings = getattr(request.app.state, "settings", None)
    secret = app_settings.jwt_secret if app_settings is not None else None
    conformance_mode = bool(getattr(request.app.state, "conformance_mode", False))

    now = utc_now_iso()
    org = Organization(
        id=new_id("org"),
        name=sanitize_untrusted_content(body.organization_name.strip(), max_length=200),
        slug=f"org-{secrets.token_hex(4)}",
        autonomy_level=get_settings().default_autonomy_level,
        created_at=now,
    )
    user = User(
        id=new_id("usr"),
        email=email,
        password_hash=pwd_hash,
        display_name=(
            sanitize_untrusted_content(body.display_name.strip(), max_length=200)
            if body.display_name
            else email.split("@", 1)[0]
        ),
        created_at=now,
    )
    session.add_all([org, user])
    await session.flush()

    session.add(
        OrganizationMember(
            id=new_id("mem"),
            organization_id=org.id,
            user_id=user.id,
            role="owner",
            created_at=now,
        )
    )
    if not conformance_mode:
        await _bootstrap_org_defaults(session, org.id)
    token = await _issue_session(session, user, org.id, secret=secret)
    session.add(
        AuditLog(
            id=new_id("aud"),
            organization_id=org.id,
            actor_id=user.id,
            action="auth.owner_setup",
            decision="allowed",
            details_json=json.dumps({"email": email}),
            created_at=now,
        )
    )
    await session.commit()
    if not conformance_mode:
        _set_session_cookie(response, token)
    return {
        "token": token,
        "access_token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "role": "owner",
            "organization_id": org.id,
        },
    }


@router.post("/api/auth/register-org", status_code=status.HTTP_201_CREATED)
async def register_organization(
    body: RegisterOrgRequest,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    email = sanitize_untrusted_content(body.email.strip().lower(), max_length=255)
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Email is already registered")
    try:
        pwd_hash = hash_password(body.password)
    except SecurityViolationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    now = utc_now_iso()
    org = Organization(
        id=new_id("org"),
        name=sanitize_untrusted_content(body.organization_name.strip(), max_length=200),
        slug=f"org-{secrets.token_hex(5)}",
        autonomy_level=get_settings().default_autonomy_level,
        created_at=now,
    )
    user = User(
        id=new_id("usr"),
        email=email,
        password_hash=pwd_hash,
        display_name=email.split("@", 1)[0],
        created_at=now,
    )
    session.add_all([org, user])
    await session.flush()
    session.add(
        OrganizationMember(
            id=new_id("mem"),
            organization_id=org.id,
            user_id=user.id,
            role="owner",
            created_at=now,
        )
    )
    await _bootstrap_org_defaults(session, org.id)
    token = await _issue_session(session, user, org.id)
    await session.commit()
    _set_session_cookie(response, token)
    return {
        "token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "role": "owner",
            "organization_id": org.id,
        },
    }


@router.post("/api/auth/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    email = body.email.strip().lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    mem = (
        await session.execute(
            select(OrganizationMember)
            .where(OrganizationMember.user_id == user.id)
            .order_by(OrganizationMember.created_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if mem is None:
        raise HTTPException(status_code=403, detail="User has no organization membership")

    app_settings = getattr(request.app.state, "settings", None)
    secret = app_settings.jwt_secret if app_settings is not None else None
    token = await _issue_session(session, user, mem.organization_id, secret=secret)
    await session.commit()
    _set_session_cookie(response, token)
    return {
        "token": token,
        "access_token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "role": mem.role,
            "organization_id": mem.organization_id,
        },
    }


@router.post("/api/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    principal: Principal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    auth_row = await session.get(AuthSession, principal.session_id)
    if auth_row is not None:
        auth_row.revoked = True
    await session.commit()
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/api/auth/me")
async def auth_me(principal: Principal = Depends(get_current_principal)) -> dict[str, Any]:
    return {
        "id": principal.user_id,
        "email": principal.email,
        "role": principal.role,
        "organization_id": principal.organization_id,
        "user": {
            "id": principal.user_id,
            "email": principal.email,
            "role": principal.role,
        },
        "organization": {
            "id": principal.organization_id,
            "role": principal.role,
        },
    }


@router.post("/api/organizations/members", status_code=status.HTTP_201_CREATED)
@router.post("/api/members", status_code=status.HTTP_201_CREATED)
async def add_org_member(
    body: AddMemberRequest,
    request: Request,
    principal: Principal = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    email = sanitize_untrusted_content(body.email.strip().lower(), max_length=255)
    existing = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Email is already registered")
    user = User(
        id=new_id("usr"),
        email=email,
        password_hash=hash_password(body.password),
        display_name=(
            sanitize_untrusted_content(body.display_name.strip(), max_length=200)
            if body.display_name
            else email.split("@", 1)[0]
        ),
        created_at=utc_now_iso(),
    )
    session.add(user)
    await session.flush()
    session.add(
        OrganizationMember(
            id=new_id("mem"),
            organization_id=principal.organization_id,
            user_id=user.id,
            role=body.role,
            created_at=utc_now_iso(),
        )
    )
    app_settings = getattr(request.app.state, "settings", None)
    secret = app_settings.jwt_secret if app_settings is not None else None
    token = await _issue_session(session, user, principal.organization_id, secret=secret)
    await session.commit()
    return {
        "id": user.id,
        "email": user.email,
        "role": body.role,
        "organization_id": principal.organization_id,
        "token": token,
        "access_token": token,
    }
