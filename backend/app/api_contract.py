"""The backend's machine-readable view of the shared API contract (``docs/API.md``).

``docs/API.md`` is the single contract the dashboard, the orchestrator engine and
the FastAPI backend all code against (docs/SPEC.md §4.3 "single sources of
truth"). The document is Markdown because humans review it; this module is the
one place where the same contract is available to Python, so that:

* the route table below can be asserted against ``docs/API.md`` in a test, and
* the routes the task contract names explicitly — ``/api/auth/me``,
  ``/api/connections/browser/devices``, ``/api/agents``,
  ``/api/runs/{id}/events`` and the ``/ws`` run-event socket — have a stable,
  importable name instead of a string repeated in four places.

The REST rows mirror the endpoint table in ``docs/API.md`` exactly, in the same
order. ``CONTRACT_REST_ROUTES`` is *documentation index*, not routing: the
routers in ``backend/app/api/`` remain the implementation, and a test
(``tests/acceptance/test_api_contract.py``) fails if the two diverge in either
direction.

WebSocket endpoints are listed separately (``CONTRACT_WEBSOCKET_ROUTES``)
because they cannot appear in the Markdown REST table: that table is parsed by
``frontend/src/api/client-contract.test.ts`` and
``tests/acceptance/test_full_flow.py`` and is locked to the REST-only surface of
``API_ENDPOINTS`` in ``frontend/src/api/client.ts``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

#: Path of the shared contract document, relative to the repository root.
API_CONTRACT_PATH: Final[str] = "docs/API.md"


@dataclass(frozen=True, slots=True)
class ContractRoute:
    """One row of the shared contract.

    ``path`` is the *conceptual* path the document uses: a single primary-key
    placeholder is written ``{id}`` because that is what a caller substitutes,
    whichever name the route function picked for the parameter. Compare it with
    a concrete FastAPI path through :func:`normalize_contract_path`, never as a
    raw string.
    """

    method: str
    path: str
    purpose: str


#: Every REST endpoint documented in ``docs/API.md`` (same order as the table).
CONTRACT_REST_ROUTES: Final[tuple[ContractRoute, ...]] = (
    ContractRoute("GET", "/api/health", "Public health probe (also exposed as /health)."),
    ContractRoute("GET", "/api/auth/status", "Whether first-run owner setup is complete."),
    ContractRoute("POST", "/api/auth/setup", "First-run owner account and organization."),
    ContractRoute("POST", "/api/auth/login", "Authenticate and issue a session."),
    ContractRoute("POST", "/api/auth/logout", "Revoke the active session."),
    ContractRoute("GET", "/api/auth/me", "The authenticated principal and organization role."),
    ContractRoute("GET", "/api/agents", "List the organization's agents."),
    ContractRoute("POST", "/api/agents", "Create an agent and its initial version."),
    ContractRoute("GET", "/api/agents/{id}", "Fetch one agent by id."),
    ContractRoute("PATCH", "/api/agents/{id}", "Update an agent and record a version."),
    ContractRoute("DELETE", "/api/agents/{id}", "Delete an agent."),
    ContractRoute("GET", "/api/agents/{id}/versions", "List an agent's immutable versions."),
    ContractRoute("GET", "/api/connections", "List provider connections."),
    ContractRoute("POST", "/api/connections", "Create a provider connection."),
    ContractRoute(
        "GET", "/api/connections/browser/devices", "List paired browser devices and tab states."
    ),
    ContractRoute("POST", "/api/connections/browser/pair/start", "Issue a one-time pairing code."),
    ContractRoute("POST", "/api/connections/browser/pair/complete", "Pair a browser device."),
    ContractRoute(
        "POST",
        "/api/connections/browser/devices/{id}/revoke",
        "Revoke a paired browser device credential.",
    ),
    ContractRoute("GET", "/api/conversations", "List conversations."),
    ContractRoute("POST", "/api/conversations", "Create a conversation for an agent."),
    ContractRoute("GET", "/api/conversations/{id}/messages", "List messages, oldest first."),
    ContractRoute(
        "POST", "/api/conversations/{id}/messages", "Send a user message and execute a run."
    ),
    ContractRoute("GET", "/api/runs", "List runs, newest first."),
    ContractRoute("POST", "/api/runs", "Start an agent run directly."),
    ContractRoute("GET", "/api/runs/{id}", "Fetch a single run by id."),
    ContractRoute("GET", "/api/runs/{id}/events", "List a run's events by ascending sequence."),
    ContractRoute("POST", "/api/runs/{id}/cancel", "Cancel an active or paused run."),
    ContractRoute("POST", "/api/runs/{id}/resume", "Resume a paused run from checkpoint."),
    ContractRoute("GET", "/api/approvals", "List approval requests, newest first."),
    ContractRoute("GET", "/api/approvals/{id}", "Fetch one approval request by id."),
    ContractRoute("POST", "/api/approvals/{id}/decide", "Approve or reject and resume the run."),
    ContractRoute("GET", "/api/system/emergency-stop", "Read the global kill-switch state."),
    ContractRoute("POST", "/api/system/emergency-stop", "Engage the global kill switch."),
    ContractRoute(
        "POST", "/api/system/emergency-stop/clear", "Clear the kill switch (owner/admin)."
    ),
)


#: Routes the backend serves that the Markdown table does not list.
#:
#: They are real, authenticated endpoints, but they are not part of the dashboard
#: contract: ``frontend/src/api/client.ts`` has no client method for any of them,
#: and that table is locked to the client's ``API_ENDPOINTS`` by
#: ``frontend/src/api/client-test.test.ts`` and by the ``len(doc_routes) == 34``
#: lockstep assertion in ``tests/acceptance/test_full_flow.py``. They are
#: documented in the "Internal and operator routes" section of ``docs/API.md``
#: instead of the table, and each one carries its own authentication test (Q5).
#:
#: Adding a client method for one of these means moving it into the table (and
#: into ``CONTRACT_REST_ROUTES``) — the two tests above will then demand it.
BACKEND_EXTRA_REST_ROUTES: Final[tuple[ContractRoute, ...]] = (
    ContractRoute("POST", "/api/auth/register-org", "Self-service organization registration."),
    ContractRoute("POST", "/api/organizations/members", "Add a member to an organization."),
    ContractRoute("POST", "/api/members", "Alias of the organizational member route."),
    ContractRoute("GET", "/api/events", "The organization-wide event timeline."),
    ContractRoute("POST", "/api/runs/{id}/start", "Mark a queued run as running."),
    ContractRoute("POST", "/api/runs/{id}/pause", "Pause a running run."),
    ContractRoute("POST", "/api/runs/{id}/complete", "Mark a run complete and store output."),
    ContractRoute("GET", "/api/tools", "List the tool registry."),
    ContractRoute("POST", "/api/tools/invoke", "Invoke a registered tool directly."),
    ContractRoute("POST", "/api/tools/sync-builtin", "Materialise the built-in tools."),
    ContractRoute("GET", "/api/missions", "List missions."),
    ContractRoute("POST", "/api/missions", "Create a mission and its tasks."),
    ContractRoute("GET", "/api/audit", "Read the organization's audit log."),
    ContractRoute("GET", "/api/audit-logs", "Alias of the audit log."),
    ContractRoute("GET", "/api/kill-switch", "Read the organization kill switch."),
    ContractRoute("POST", "/api/kill-switch", "Engage or clear the organization kill switch."),
    ContractRoute("GET", "/api/system/autonomy", "Read the global autonomy ceilings."),
    ContractRoute("PUT", "/api/system/autonomy", "Update the global autonomy ceilings."),
    ContractRoute("GET", "/api/system/action-policy", "Read the action policy."),
    ContractRoute("PUT", "/api/system/action-policy", "Replace the action policy."),
    ContractRoute("POST", "/api/system/action-policy/evaluate", "Evaluate an action request."),
    ContractRoute("PUT", "/api/policies/{id}", "Update one action policy row."),
    ContractRoute("POST", "/api/devices/pair", "Pair a browser device."),
    ContractRoute("POST", "/api/devices/{id}/tabs", "Register a tab for a device."),
    ContractRoute("PATCH", "/api/browser-sessions/{id}", "Update a browser session's state."),
    ContractRoute(
        "GET", "/api/connections/browser/adapters/{id}", "Read a provider adapter document."
    ),
    ContractRoute(
        "PUT", "/api/connections/browser/adapters/{id}", "Replace a provider adapter document."
    ),
    ContractRoute("GET", "/api/connections/{id}/capabilities", "Read a connection's capabilities."),
)

#: The live run-event socket. ``/ws`` is the documented root; the concrete route
#: is ``/ws/runs/{run_id}`` and it replays from ``?after_sequence=`` (SPEC §7).
CONTRACT_WEBSOCKET_ROUTES: Final[tuple[ContractRoute, ...]] = (
    ContractRoute(
        "WS",
        "/ws/runs/{run_id}",
        "Live run events: replays from ?after_sequence= then streams; closes 4401/4403/4404.",
    ),
)

#: The websocket root the frontend and the E2E journeys connect to.
WEBSOCKET_ROOT: Final[str] = "/ws"

#: Routes named by the interface-structure task; kept as an explicit list so a
#: rename of any of them breaks a named test rather than a generic one.
REQUIRED_CONTRACT_ROUTES: Final[tuple[tuple[str, str], ...]] = (
    ("GET", "/api/auth/me"),
    ("GET", "/api/connections/browser/devices"),
    ("GET", "/api/agents"),
    ("GET", "/api/runs/{id}/events"),
    ("WS", "/ws"),
)


def _is_websocket_route(path: str) -> bool:
    """Return True when a candidate route belongs to the websocket root."""
    return path == WEBSOCKET_ROOT or path.startswith(f"{WEBSOCKET_ROOT}/")


_PARAM_SEGMENT = re.compile(r"\{[^}]*\}")


def normalize_contract_path(path: str) -> str:
    """Collapse any placeholder spelling onto the contract's ``{id}``.

    ``/api/runs/{run_id}/events`` and ``/api/runs/{id}/events`` describe the same
    resource, so both normalize to ``/api/runs/{id}/events``. This is the single
    translation between a contract row and ``FastAPI().openapi()["paths"]``.
    """
    return _PARAM_SEGMENT.sub("{id}", path)


def _rest_routes_of(application: object) -> list[tuple[str, str]]:
    """Return ``(METHOD, path)`` for every ``/api/`` route, placeholders intact."""
    from fastapi import FastAPI  # imported lazily so this module stays dependency-free

    if not isinstance(application, FastAPI):
        raise TypeError("a FastAPI application is required")

    routes: list[tuple[str, str]] = []
    for path, methods in application.openapi()["paths"].items():
        if not path.startswith("/api/"):
            continue
        for method in methods:
            routes.append((method.upper(), path))
    return routes


def backend_routes(application: object) -> set[tuple[str, str]]:
    """Every REST route of ``application`` as ``(METHOD, normalized path)``.

    Only ``/api/`` paths are returned: the contract covers the JSON surface the
    dashboard consumes, and FastAPI's own documentation routes are not part of it.
    """
    return {
        (method, normalize_contract_path(path)) for method, path in _rest_routes_of(application)
    }


def documented_route_set() -> set[tuple[str, str]]:
    """Every REST route the contract accounts for: the table plus the appendix."""
    return {
        (route.method, normalize_contract_path(route.path))
        for route in (*CONTRACT_REST_ROUTES, *BACKEND_EXTRA_REST_ROUTES)
    }


def undocumented_routes(application: object) -> list[tuple[str, str]]:
    """Routes the application serves that no part of ``docs/API.md`` accounts for.

    An empty result is the property the contract test asserts: the backend may
    not grow an endpoint that the shared document does not mention, even if it
    is internal.
    """
    return sorted(backend_routes(application) - documented_route_set())


def served_parameter_names(
    application: object,
) -> list[tuple[str, str]]:
    """``(concrete path, documented path)`` pairs that need a parameter-name check.

    FastAPI derives the parameter name from the route function signature while
    the document names it ``{id}``; the pairing lets a test prove every concrete
    path maps onto a documented row without demanding identical spellings.
    """
    documented = {normalize_contract_path(route.path) for route in CONTRACT_REST_ROUTES}
    return sorted(
        {
            (path, normalize_contract_path(path))
            for _method, path in _rest_routes_of(application)
            if "{" in path and normalize_contract_path(path) in documented
        }
    )


def websocket_paths(application: object) -> set[str]:
    """Collect the websocket endpoint paths declared on a FastAPI application."""
    from fastapi import FastAPI
    from starlette.routing import WebSocketRoute

    if not isinstance(application, FastAPI):
        raise TypeError("a FastAPI application is required")

    return {
        route.path
        for route in application.routes
        if isinstance(route, WebSocketRoute) and _is_websocket_route(route.path)
    }
