"""Typed provider failures and the routing taxonomy shared by the connection layer.

``docs/SPEC.md`` §4.4 defines one connection interface for every provider kind and
§13.3 defines when a blocked provider hands its queued work to another
connection. Both need one vocabulary for "why did this hop fail", so the codes
live here instead of being invented per provider.

The taxonomy is deliberately small. A code answers exactly one question the
router asks: *may the queued work move to the next connection the owner
configured?* Nothing here decides how a failure is repaired, and nothing here
ever turns a human wall into a solved wall.
"""

from __future__ import annotations

from typing import Literal

ProviderErrorCode = Literal[
    "AUTHENTICATION_FAILED",
    "CONNECTION_DISABLED",
    "CONTEXT_TOO_LONG",
    "INVALID_REQUEST",
    "MODEL_NOT_FOUND",
    "PERMISSION_DENIED",
    "PROVIDER_ERROR",
    "PROVIDER_OVERLOADED",
    "PROVIDER_UNAVAILABLE",
    "RATE_LIMITED",
    "SELECTOR_NOT_FOUND",
    "SESSION_EXPIRED",
    "USER_ACTION_REQUIRED",
]

#: Failures that hand the queued work to the next connection of the
#: owner-configured fallback chain (SPEC §13.3). Everything else is terminal:
#: the chain is never left silently for a connection outside it.
FALLBACK_ELIGIBLE_CODES: frozenset[str] = frozenset(
    {
        "PROVIDER_OVERLOADED",
        "PROVIDER_UNAVAILABLE",
        "RATE_LIMITED",
        "SESSION_EXPIRED",
        "USER_ACTION_REQUIRED",
    }
)

#: A human wall: CAPTCHA, login wall, verification page or terms prompt.
#: The product reports it and waits for a human; it never solves, bypasses or
#: works around it (SPEC §3.1, §5.2).
WALL_CODES: frozenset[str] = frozenset({"USER_ACTION_REQUIRED"})

#: Failures that the same connection may resolve on a later attempt.
RETRYABLE_CODES: frozenset[str] = frozenset(
    {
        "PROVIDER_OVERLOADED",
        "PROVIDER_UNAVAILABLE",
        "RATE_LIMITED",
    }
)


class ProviderError(RuntimeError):
    """A typed provider failure the router can classify.

    ``code`` is the routing vocabulary; the message is for operators and is
    redacted by the caller before it reaches a log or an event payload.
    """

    def __init__(
        self,
        code: ProviderErrorCode,
        message: str,
        *,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.code: ProviderErrorCode = code
        self.retryable = code in RETRYABLE_CODES if retryable is None else retryable

    def to_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": str(self), "retryable": self.retryable}
