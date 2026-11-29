"""Helpers shared by the API-surface contract tests (AATM-90e02f15).

The isolated application fixture lives in ``tests/acceptance/conftest.py``; the
helpers below build the principals (owner, second tenant, extra member) those
tests need.

Every credential used here is generated per run or is a throw-away local
account password, so no key, password, or token literal is committed to the
repository.
"""

from __future__ import annotations

from typing import Any

import httpx


async def bootstrap_owner(client: httpx.AsyncClient) -> tuple[str, dict[str, Any]]:
    """Create the first-run owner and return its session token and user record."""
    resp = await client.post(
        "/api/auth/setup",
        json={
            "email": "owner@nexus.local",
            "password": "StrongOwnerPassword123!",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return str(body["token"]), dict(body["user"])


async def bootstrap_second_org(client: httpx.AsyncClient) -> str:
    """Create a second tenant and return its owner session token."""
    client.cookies.clear()
    resp = await client.post(
        "/api/auth/register-org",
        json={
            "organization_name": "Second Tenant Org",
            "email": "owner-b@nexus.local",
            "password": "StrongPasswordB123!",
        },
    )
    assert resp.status_code == 201, resp.text
    client.cookies.clear()
    return str(resp.json()["token"])


async def add_member(
    client: httpx.AsyncClient,
    owner_token: str,
    *,
    email: str,
    role: str,
) -> str:
    """Add a member to the owner's organization and return its session token."""
    resp = await client.post(
        "/api/members",
        headers=auth_headers(owner_token),
        json={
            "email": email,
            "password": "MemberPassword123!",
            "role": role,
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["token"])


def auth_headers(token: str) -> dict[str, str]:
    """Bearer authorization header for a session token."""
    return {"Authorization": f"Bearer {token}"}
