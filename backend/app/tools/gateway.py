"""Tool Registry + Tool Gateway enforcing JSON Schema, allow-lists, Autonomy Policy, and Audit."""

from __future__ import annotations

import ast
import fnmatch
import json
import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
import jsonschema
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import (
    POLICY_CONFIRMATION_PHRASE,
    SecurityViolationError,
    redact_secrets,
    sanitize_untrusted_content,
)
from backend.app.models import ActionPolicy, AuditLog, new_id, utc_now_iso

PolicyEffect = Literal["allow", "ask", "deny"]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    requires_approval: bool
    leaves_sandbox: bool
    handler: Callable[[dict[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class ToolCallDecision:
    effect: PolicyEffect
    reason: str


@dataclass(frozen=True)
class ToolExecutionOutcome:
    status: Literal["executed", "approval_required", "denied"]
    output: str | None
    reason: str


_ALLOWED_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _eval_math_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_math_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd | ast.USub):
        val = _eval_math_node(node.operand)
        return val if isinstance(node.op, ast.UAdd) else -val
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BIN_OPS:
        left = _eval_math_node(node.left)
        right = _eval_math_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent exceeds safe limit")
        return _ALLOWED_BIN_OPS[type(node.op)](left, right)
    raise ValueError("Unsupported arithmetic expression")


async def _run_calculator(args: dict[str, Any]) -> str:
    expr = sanitize_untrusted_content(str(args["expression"]), max_length=256)
    parsed = ast.parse(expr, mode="eval")
    result = _eval_math_node(parsed)
    if result.is_integer():
        return str(int(result))
    return f"{result:.6g}"


async def _run_current_time(_args: dict[str, Any]) -> str:
    return utc_now_iso()


DEFAULT_HTTP_ALLOWLIST: frozenset[str] = frozenset({"example.com", "api.github.com"})


async def _run_http_get(args: dict[str, Any]) -> str:
    url = str(args["url"])
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise ValueError("Invalid HTTP URL")
    host = parsed.hostname.lower()
    allowed = set(args.get("allowed_hosts") or DEFAULT_HTTP_ALLOWLIST)
    if host not in allowed:
        raise PermissionError(f"Host {host!r} is not in the HTTP GET allow-list")
    if args.get("dry_run", True):
        return f"Allow-listed GET verified for https://{host}{parsed.path or '/'}"
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url)
        return sanitize_untrusted_content(resp.text[:4000], max_length=4000)


async def _run_knowledge_search(_args: dict[str, Any]) -> str:
    # SPEC §6 Phase 2.7 & §3.3: honest stub returning "not configured".
    return "not configured"


async def _run_workspace_note(args: dict[str, Any]) -> str:
    note = sanitize_untrusted_content(str(args["note"]), max_length=4000)
    return f"Saved workspace note: {note}"


class ToolRegistry:
    """Registry of safe built-in and registered tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def list_specs(self) -> list[ToolSpec]:
        return list(self._tools.values())


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="calculator",
            description="Evaluate arithmetic expressions safely without eval().",
            input_schema={
                "type": "object",
                "required": ["expression"],
                "properties": {"expression": {"type": "string", "minLength": 1}},
                "additionalProperties": False,
            },
            requires_approval=False,
            leaves_sandbox=False,
            handler=_run_calculator,
        )
    )
    registry.register(
        ToolSpec(
            name="current_time",
            description="Return current UTC timestamp in ISO-8601 format.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            requires_approval=False,
            leaves_sandbox=False,
            handler=_run_current_time,
        )
    )
    registry.register(
        ToolSpec(
            name="http_get",
            description="Perform an HTTP GET against an explicitly allow-listed host.",
            input_schema={
                "type": "object",
                "required": ["url"],
                "properties": {
                    "url": {"type": "string", "minLength": 8},
                    "dry_run": {"type": "boolean"},
                    "allowed_hosts": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
            requires_approval=False,
            leaves_sandbox=True,
            handler=_run_http_get,
        )
    )
    registry.register(
        ToolSpec(
            name="knowledge_search",
            description="Query configured knowledge bases (stub until configured).",
            input_schema={
                "type": "object",
                "required": ["query"],
                "properties": {"query": {"type": "string", "minLength": 1}},
                "additionalProperties": False,
            },
            requires_approval=False,
            leaves_sandbox=False,
            handler=_run_knowledge_search,
        )
    )
    registry.register(
        ToolSpec(
            name="workspace_note",
            description="Record an external mission note (approval-gated in Manual/Assisted).",
            input_schema={
                "type": "object",
                "required": ["note"],
                "properties": {"note": {"type": "string", "minLength": 1}},
                "additionalProperties": False,
            },
            requires_approval=True,
            leaves_sandbox=True,
            handler=_run_workspace_note,
        )
    )
    return registry


default_tool_registry = build_default_registry()


DEFAULT_LEVEL3_ASK_RULES: list[dict[str, Any]] = [
    {"tool": "git_force_push", "effect": "ask", "reason": "Protected branch force-push"},
    {"tool": "delete_outside_workspace", "effect": "ask", "reason": "Deletes host files"},
    {"tool": "external_payment", "effect": "ask", "reason": "Irreversible payment"},
    {"tool": "external_message", "effect": "ask", "reason": "External communication"},
    {"tool": "workspace_note", "effect": "ask", "reason": "External note requires confirmation"},
]


class ActionPolicyService:
    """Versioned action-policy evaluation per autonomy level (SPEC §13.1 & §13.2)."""

    async def get_active_rules(
        self,
        session: AsyncSession,
        organization_id: str,
        autonomy_level: int,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(ActionPolicy)
            .where(
                ActionPolicy.organization_id == organization_id,
                ActionPolicy.autonomy_level == autonomy_level,
            )
            .order_by(ActionPolicy.version.desc())
            .limit(1)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is not None:
            loaded = json.loads(row.rules_json)
            if isinstance(loaded, list):
                return loaded
        if autonomy_level == 3:
            return list(DEFAULT_LEVEL3_ASK_RULES)
        return []

    async def save_policy(
        self,
        session: AsyncSession,
        *,
        organization_id: str,
        actor_id: str,
        autonomy_level: int,
        rules: list[dict[str, Any]],
        host_execution_enabled: bool = False,
        confirmation_phrase: str | None = None,
    ) -> ActionPolicy:
        ask_rules = [r for r in rules if r.get("effect") == "ask"]
        if (autonomy_level == 3 and len(ask_rules) == 0) or host_execution_enabled:
            if confirmation_phrase != POLICY_CONFIRMATION_PHRASE:
                raise SecurityViolationError(
                    f"Confirmation phrase {POLICY_CONFIRMATION_PHRASE!r} is required to empty "
                    "the ask list or enable host execution"
                )

        stmt = (
            select(ActionPolicy)
            .where(
                ActionPolicy.organization_id == organization_id,
                ActionPolicy.autonomy_level == autonomy_level,
            )
            .order_by(ActionPolicy.version.desc())
            .limit(1)
        )
        prev = (await session.execute(stmt)).scalar_one_or_none()
        next_version = (prev.version + 1) if prev is not None else 1

        policy = ActionPolicy(
            id=new_id("pol"),
            organization_id=organization_id,
            autonomy_level=autonomy_level,
            version=next_version,
            rules_json=json.dumps(rules, ensure_ascii=False),
            host_execution_enabled=host_execution_enabled,
            created_at=utc_now_iso(),
        )
        session.add(policy)
        session.add(
            AuditLog(
                id=new_id("aud"),
                organization_id=organization_id,
                actor_id=actor_id,
                action="policy.updated",
                decision="allowed",
                details_json=json.dumps(
                    {
                        "autonomy_level": autonomy_level,
                        "version": next_version,
                        "host_execution_enabled": host_execution_enabled,
                        "rule_count": len(rules),
                    }
                ),
                created_at=utc_now_iso(),
            )
        )
        await session.flush()
        return policy


class ToolGateway:
    """Centralized Tool Gateway: every tool call passes through validation, policy, and audit."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        policy_service: ActionPolicyService | None = None,
    ) -> None:
        self.registry = registry or default_tool_registry
        self.policy_service = policy_service or ActionPolicyService()

    async def _write_audit(
        self,
        session: AsyncSession,
        *,
        organization_id: str,
        actor_id: str | None,
        run_id: str | None,
        tool_name: str,
        decision: str,
        details: dict[str, Any],
    ) -> None:
        session.add(
            AuditLog(
                id=new_id("aud"),
                organization_id=organization_id,
                actor_id=actor_id,
                run_id=run_id,
                action=f"tool.{tool_name}",
                decision=decision,
                details_json=json.dumps(redact_secrets(details), ensure_ascii=False),
                created_at=utc_now_iso(),
            )
        )
        await session.flush()

    async def evaluate_policy(
        self,
        session: AsyncSession,
        *,
        organization_id: str,
        agent_id: str,
        autonomy_level: int,
        spec: ToolSpec,
        arguments: dict[str, Any],
    ) -> ToolCallDecision:
        rules = await self.policy_service.get_active_rules(session, organization_id, autonomy_level)
        for rule in rules:
            tool_pat = str(rule.get("tool", "*"))
            agent_pat = str(rule.get("agent", "*"))
            if fnmatch.fnmatch(spec.name, tool_pat) and fnmatch.fnmatch(agent_id, agent_pat):
                host_pat = rule.get("host")
                if host_pat and "url" in arguments:
                    parsed_host = urlparse(str(arguments["url"])).hostname or ""
                    if not fnmatch.fnmatch(parsed_host, str(host_pat)):
                        continue
                effect_raw = str(rule.get("effect", "ask"))
                effect: PolicyEffect = (
                    effect_raw if effect_raw in {"allow", "ask", "deny"} else "ask"  # type: ignore[assignment]
                )
                return ToolCallDecision(
                    effect=effect,
                    reason=str(rule.get("reason", f"Matched policy rule for {tool_pat}")),
                )

        if autonomy_level == 0:
            return ToolCallDecision("ask", "Autonomy Level 0 (Manual) asks before every tool call")
        if autonomy_level == 1:
            if spec.requires_approval:
                return ToolCallDecision(
                    "ask", "Autonomy Level 1 (Assisted) asks on approval-flagged tools"
                )
            return ToolCallDecision("allow", "Safe tool allowed in Assisted mode")
        if autonomy_level == 2:
            if spec.requires_approval and spec.leaves_sandbox:
                return ToolCallDecision(
                    "ask", "Autonomy Level 2 (Autopilot) asks on external approval-flagged actions"
                )
            return ToolCallDecision("allow", "Allowed in Autopilot mode")
        return ToolCallDecision("allow", "Allowed in Full-auto Level 3 sandbox policy")

    async def execute_or_gate(
        self,
        session: AsyncSession,
        *,
        organization_id: str,
        agent_id: str,
        allowed_tools: set[str],
        autonomy_level: int,
        tool_name: str,
        arguments: dict[str, Any],
        run_id: str | None = None,
        actor_id: str | None = None,
        approved_override: bool = False,
    ) -> ToolExecutionOutcome:
        spec = self.registry.get(tool_name)
        if spec is None:
            await self._write_audit(
                session,
                organization_id=organization_id,
                actor_id=actor_id,
                run_id=run_id,
                tool_name=tool_name,
                decision="denied",
                details={"reason": "unknown_tool", "arguments": arguments},
            )
            return ToolExecutionOutcome("denied", None, f"Tool {tool_name!r} is not registered")

        if tool_name not in allowed_tools:
            await self._write_audit(
                session,
                organization_id=organization_id,
                actor_id=actor_id,
                run_id=run_id,
                tool_name=tool_name,
                decision="denied",
                details={"reason": "not_in_agent_allowlist", "agent_id": agent_id},
            )
            return ToolExecutionOutcome(
                "denied", None, f"Tool {tool_name!r} is not in agent {agent_id}'s allow-list"
            )

        try:
            jsonschema.validate(instance=arguments, schema=spec.input_schema)
        except jsonschema.ValidationError as exc:
            await self._write_audit(
                session,
                organization_id=organization_id,
                actor_id=actor_id,
                run_id=run_id,
                tool_name=tool_name,
                decision="validation_failed",
                details={"error": exc.message, "arguments": arguments},
            )
            return ToolExecutionOutcome("denied", None, f"Invalid tool arguments: {exc.message}")

        if not approved_override:
            decision = await self.evaluate_policy(
                session,
                organization_id=organization_id,
                agent_id=agent_id,
                autonomy_level=autonomy_level,
                spec=spec,
                arguments=arguments,
            )
            if decision.effect == "deny":
                await self._write_audit(
                    session,
                    organization_id=organization_id,
                    actor_id=actor_id,
                    run_id=run_id,
                    tool_name=tool_name,
                    decision="denied",
                    details={"reason": decision.reason, "arguments": arguments},
                )
                return ToolExecutionOutcome("denied", None, decision.reason)
            if decision.effect == "ask":
                await self._write_audit(
                    session,
                    organization_id=organization_id,
                    actor_id=actor_id,
                    run_id=run_id,
                    tool_name=tool_name,
                    decision="approval_required",
                    details={"reason": decision.reason, "arguments": arguments},
                )
                return ToolExecutionOutcome("approval_required", None, decision.reason)

        try:
            output = await spec.handler(arguments)
        except Exception as exc:
            await self._write_audit(
                session,
                organization_id=organization_id,
                actor_id=actor_id,
                run_id=run_id,
                tool_name=tool_name,
                decision="execution_failed",
                details={"error": str(exc), "arguments": arguments},
            )
            return ToolExecutionOutcome("denied", None, f"Tool error: {exc}")

        await self._write_audit(
            session,
            organization_id=organization_id,
            actor_id=actor_id,
            run_id=run_id,
            tool_name=tool_name,
            decision="allowed",
            details={"arguments": arguments, "output_length": len(output)},
        )
        return ToolExecutionOutcome("executed", output, "Executed through Tool Gateway")
