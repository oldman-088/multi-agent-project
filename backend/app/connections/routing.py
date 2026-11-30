"""Provider routing and the owner-configured fallback chain.

``docs/SPEC.md`` §13.3 is explicit about two rules that this module implements:

* a blocked tab never blocks the mission — when a provider reports
  ``WAITING_FOR_USER``, ``RATE_LIMITED`` or ``SESSION_EXPIRED`` the queued work
  moves to the **fallback chain the owner configured**;
* **nothing switches silently outside that chain**.

The chain is therefore data, not policy hidden inside a connection: it is built
from the owner-configured links between connections, it is walked in order, and
a hop is only skipped for a failure the taxonomy marks as eligible. Every
attempt is recorded, and a human wall is reported as a wall — never solved,
bypassed or worked around (SPEC §3.1, §5.2).
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from backend.app.connections.base import (
    ConnectionCapabilities,
    ConnectionHealth,
    ConnectionKind,
    GenerationChunk,
    GenerationRequest,
    GenerationResult,
    ModelConnection,
)
from backend.app.connections.errors import (
    FALLBACK_ELIGIBLE_CODES,
    WALL_CODES,
    ProviderError,
)
from integrations.browser_bridge.protocol import BridgeExecutionError

#: Bridge error codes mapped onto the routing taxonomy. The mapping is
#: explicit so an unknown bridge code can never be mistaken for an eligible
#: one.
_BRIDGE_ERROR_CODES: dict[str, str] = {
    "SELECTOR_NOT_FOUND": "SELECTOR_NOT_FOUND",
    "SEND_FAILED": "PROVIDER_ERROR",
    "GENERATION_TIMEOUT": "PROVIDER_UNAVAILABLE",
    "SESSION_EXPIRED": "SESSION_EXPIRED",
    "RATE_LIMITED": "RATE_LIMITED",
    "USER_ACTION_REQUIRED": "USER_ACTION_REQUIRED",
    "TOOL_CALL_LIMIT": "PROVIDER_ERROR",
    "UNCERTAIN_SUBMISSION": "PROVIDER_ERROR",
}


def classify_bridge_error(code: str) -> str:
    """Map a bridge error code onto the routing taxonomy.

    ``UNCERTAIN_SUBMISSION`` deliberately maps to a terminal code: the page may
    or may not have received the prompt, so the work is never resubmitted and
    never handed to another connection.
    """
    return _BRIDGE_ERROR_CODES.get(code, "PROVIDER_ERROR")


@dataclass(frozen=True)
class RouteHop:
    """One connection of the chain the owner configured."""

    connection_id: str
    connection: ModelConnection
    is_fallback: bool = False


@dataclass(frozen=True)
class RouteAttempt:
    """What one hop of the chain did."""

    connection_id: str
    outcome: Literal["completed", "failed"]
    error_code: str | None = None
    detail: str | None = None
    duration_ms: int = 0


@dataclass(frozen=True)
class ProviderWall:
    """A human wall (CAPTCHA, login, verification page, terms prompt).

    The wall is data, not an action: it is reported so the owner can clear it,
    and the product never tries to clear it on its own.
    """

    connection_id: str
    code: str
    detail: str


@dataclass(frozen=True)
class RouteOutcome:
    """The result of running one request across the chain."""

    result: GenerationResult
    used_fallback: bool
    hop_index: int
    attempts: tuple[RouteAttempt, ...]
    wall: ProviderWall | None = None


def build_fallback_chain(
    rows: Sequence[Mapping[str, Any]],
    primary_id: str,
) -> tuple[str, ...]:
    """Return the ordered fallback ids reachable from ``primary_id``.

    The owner expresses the chain by pointing a connection at the connection
    that should take over. This walks those links in order and stops at the
    first repetition, so a cycle in the configuration cannot loop. It reads
    plain mappings and therefore needs no database access.
    """
    links: dict[str, str | None] = {
        str(row.get("id")): (
            str(row["fallback_connection_id"]) if row.get("fallback_connection_id") else None
        )
        for row in rows
    }
    chain: list[str] = []
    seen = {primary_id}
    current = links.get(primary_id)
    while current and current not in seen:
        chain.append(current)
        seen.add(current)
        current = links.get(current)
    return tuple(chain)


class ProviderRouter:
    """Runs one generation across the owner-configured chain of connections."""

    def __init__(self, hops: Sequence[RouteHop]) -> None:
        if not hops:
            raise ValueError("A provider route needs at least one connection")
        self._hops: tuple[RouteHop, ...] = tuple(hops)

    @property
    def hops(self) -> tuple[RouteHop, ...]:
        return self._hops

    @property
    def primary(self) -> ModelConnection:
        return self._hops[0].connection

    async def dispatch(self, request: GenerationRequest) -> RouteOutcome:
        """Execute the request on the first hop that can serve it.

        A hop that fails with an eligible code hands the work to the next
        connection of the chain. A hop that fails with any other code ends the
        route, and the chain is never left for a connection outside it.
        """
        attempts: list[RouteAttempt] = []
        wall: ProviderWall | None = None
        last_index = len(self._hops) - 1

        for index, hop in enumerate(self._hops):
            started = time.perf_counter()
            try:
                result = await hop.connection.generate(request)
            except (ProviderError, BridgeExecutionError) as exc:
                code = _error_code(exc)
                duration_ms = max(0, int((time.perf_counter() - started) * 1000))
                attempts.append(
                    RouteAttempt(
                        connection_id=hop.connection_id,
                        outcome="failed",
                        error_code=code,
                        detail=str(exc),
                        duration_ms=duration_ms,
                    )
                )
                if code in WALL_CODES:
                    wall = ProviderWall(
                        connection_id=hop.connection_id,
                        code=code,
                        detail=str(exc),
                    )
                if code not in FALLBACK_ELIGIBLE_CODES or index == last_index:
                    raise _reraise(exc, code) from exc
                continue

            duration_ms = max(0, int((time.perf_counter() - started) * 1000))
            attempts.append(
                RouteAttempt(
                    connection_id=hop.connection_id,
                    outcome="completed",
                    duration_ms=duration_ms,
                )
            )
            used_fallback = index > 0
            if used_fallback:
                result = replace(result, used_fallback=True)
            return RouteOutcome(
                result=result,
                used_fallback=used_fallback,
                hop_index=index,
                attempts=tuple(attempts),
                wall=wall,
            )

        raise ProviderError(  # pragma: no cover - the loop always returns or raises
            "PROVIDER_UNAVAILABLE",
            "Provider route produced no result",
        )


class RoutedConnection:
    """A :class:`ModelConnection` that runs the owner-configured fallback chain.

    The runtime keeps talking to one connection; the chain is executed behind
    it. ``last_outcome`` exposes what happened — which hop served the request
    and whether a human wall was seen along the way.
    """

    def __init__(self, router: ProviderRouter) -> None:
        self._router = router
        self._last_outcome: RouteOutcome | None = None
        self.id: str = router.primary.id
        self.kind: ConnectionKind = router.primary.kind

    @property
    def router(self) -> ProviderRouter:
        return self._router

    @property
    def last_outcome(self) -> RouteOutcome | None:
        return self._last_outcome

    @property
    def wall(self) -> ProviderWall | None:
        """The human wall seen on the way, if any."""
        return self._last_outcome.wall if self._last_outcome is not None else None

    async def capabilities(self) -> ConnectionCapabilities:
        return await self._router.primary.capabilities()

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        outcome = await self._router.dispatch(request)
        self._last_outcome = outcome
        return outcome.result

    async def stream(self, request: GenerationRequest) -> AsyncIterator[GenerationChunk]:
        """Stream from the primary connection.

        A fallback cannot take over mid-stream: the reply has already started
        arriving, so the stream is served by the first hop of the chain only.
        """
        async for chunk in self._router.primary.stream(request):
            yield chunk

    async def health(self) -> ConnectionHealth:
        return await self._router.primary.health()


def _error_code(exc: ProviderError | BridgeExecutionError) -> str:
    """Return the routing code of a provider or bridge failure."""
    if isinstance(exc, ProviderError):
        return str(exc.code)
    return classify_bridge_error(str(exc.code))


def _reraise(exc: ProviderError | BridgeExecutionError, code: str) -> BaseException:
    """Return the exception to raise when a route ends.

    A bridge failure keeps its own type so the runtime's "a human is needed"
    path stays intact. A provider failure that describes a wall is translated
    into the same bridge error, because a wall must pause the run for a human
    no matter which transport reported it.
    """
    if isinstance(exc, BridgeExecutionError):
        return exc
    if code in WALL_CODES:
        return BridgeExecutionError("USER_ACTION_REQUIRED", str(exc))
    return exc


__all__ = [
    "ProviderRouter",
    "ProviderWall",
    "RouteAttempt",
    "RouteHop",
    "RouteOutcome",
    "RoutedConnection",
    "build_fallback_chain",
    "classify_bridge_error",
]
