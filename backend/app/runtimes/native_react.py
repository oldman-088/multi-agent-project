"""Native ReAct runtime with checkpoints, loop detection, approval hooks, and kill switch."""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.connections.base import GenerationRequest, ModelConnection
from backend.app.core.config import get_settings
from backend.app.core.security import (
    redact_secrets,
    sanitize_untrusted_content,
    strip_chain_of_thought,
)
from backend.app.events.bus import EventService
from backend.app.models import (
    Agent,
    AgentVersion,
    Approval,
    AuditLog,
    Message,
    Organization,
    Run,
    SystemState,
    new_id,
    utc_now_iso,
)
from backend.app.runtimes.base import (
    EmergencyStopActiveError,
    RunHandle,
    RunSpec,
    RunState,
    RuntimeCapabilities,
)
from backend.app.tools.gateway import ToolGateway
from integrations.browser_bridge.protocol import BridgeExecutionError

EMERGENCY_STOP_KEY = "emergency_stop"


async def is_emergency_stop_engaged(session: AsyncSession) -> tuple[bool, str | None]:
    row = await session.get(SystemState, EMERGENCY_STOP_KEY)
    if row is None:
        return False, None
    data = json.loads(row.value_json)
    return bool(data.get("engaged", False)), data.get("reason")


async def engage_emergency_stop(
    session: AsyncSession,
    *,
    organization_id: str,
    actor_id: str | None,
    reason: str = "Owner activated global emergency stop",
    event_service: EventService | None = None,
) -> dict[str, Any]:
    """Activate global kill switch and cancel all active/paused runs in the organization."""
    now = utc_now_iso()
    payload = {"engaged": True, "reason": reason, "actor_id": actor_id, "engaged_at": now}
    state_row = await session.get(SystemState, EMERGENCY_STOP_KEY)
    if state_row is None:
        state_row = SystemState(
            key=EMERGENCY_STOP_KEY,
            value_json=json.dumps(payload),
            updated_at=now,
        )
        session.add(state_row)
    else:
        state_row.value_json = json.dumps(payload)
        state_row.updated_at = now

    ev_service = event_service or EventService()
    stmt = select(Run).where(
        Run.organization_id == organization_id,
        Run.status.in_(
            ["created", "started", "running", "paused", "awaiting_approval", "waiting_for_user"]
        ),
    )
    active_runs = (await session.execute(stmt)).scalars().all()
    cancelled_ids: list[str] = []
    for run_row in active_runs:
        run_row.status = "cancelled"
        run_row.error_message = reason
        run_row.updated_at = now
        cancelled_ids.append(run_row.id)
        await ev_service.emit(
            session,
            organization_id=organization_id,
            run_id=run_row.id,
            agent_id=run_row.agent_id,
            event_type="emergency_stop.engaged",
            payload={"reason": reason},
            source_runtime=run_row.source_runtime,
        )
        await ev_service.emit(
            session,
            organization_id=organization_id,
            run_id=run_row.id,
            agent_id=run_row.agent_id,
            event_type="run.cancelled",
            payload={"reason": "emergency_stop"},
            source_runtime=run_row.source_runtime,
        )

    session.add(
        AuditLog(
            id=new_id("aud"),
            organization_id=organization_id,
            actor_id=actor_id,
            action="system.emergency_stop.engaged",
            decision="engaged",
            # Redacted before persistence: the stop reason must not carry
            # secret-like values into audit views (SPEC §§3.2, 7).
            details_json=json.dumps(
                redact_secrets({"reason": reason, "cancelled_runs": cancelled_ids}),
                ensure_ascii=False,
            ),
            created_at=now,
        )
    )
    await session.flush()
    return {"engaged": True, "reason": reason, "cancelled_runs": cancelled_ids, "updated_at": now}


async def clear_emergency_stop(
    session: AsyncSession,
    *,
    organization_id: str,
    actor_id: str | None,
) -> dict[str, Any]:
    now = utc_now_iso()
    payload = {"engaged": False, "reason": None, "cleared_by": actor_id, "cleared_at": now}
    state_row = await session.get(SystemState, EMERGENCY_STOP_KEY)
    if state_row is None:
        state_row = SystemState(
            key=EMERGENCY_STOP_KEY,
            value_json=json.dumps(payload),
            updated_at=now,
        )
        session.add(state_row)
    else:
        state_row.value_json = json.dumps(payload)
        state_row.updated_at = now

    session.add(
        AuditLog(
            id=new_id("aud"),
            organization_id=organization_id,
            actor_id=actor_id,
            action="system.emergency_stop.cleared",
            decision="cleared",
            details_json=json.dumps({"cleared_by": actor_id}),
            created_at=now,
        )
    )
    await session.flush()
    return {"engaged": False, "reason": None, "updated_at": now}


def _parse_text_action(text: str) -> tuple[dict[str, Any] | None, bool]:
    """Parse ``ACTION: {"tool": "...", "arguments": {...}}`` when native tool calling is absent."""
    marker = "ACTION:"
    if marker not in text:
        return None, False
    raw_json = text.split(marker, 1)[1].strip()
    first_line = raw_json.splitlines()[0].strip() if raw_json else ""
    try:
        parsed = json.loads(first_line)
    except json.JSONDecodeError:
        return None, True
    if not isinstance(parsed, dict) or "tool" not in parsed:
        return None, True
    args = parsed.get("arguments", {})
    if not isinstance(args, dict):
        return None, True
    return {"name": str(parsed["tool"]), "arguments": args}, False


class NativeReActRuntime:
    """Built-in Native ReAct runtime implementing SPEC §4.5 & §6 Phase 2.6."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        connection_resolver: Callable[[AsyncSession, str, str | None], Any],
        tool_gateway: ToolGateway | None = None,
        event_service: EventService | None = None,
        max_repair_attempts: int = 2,
    ) -> None:
        self.name = "native"
        self._session_factory = session_factory
        self._resolve_connection = connection_resolver
        self._gateway = tool_gateway or ToolGateway()
        self._events = event_service or EventService()
        self._max_repair_attempts = max_repair_attempts

    async def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            supports_pause=True,
            supports_resume=True,
            supports_cancel=True,
            supports_streaming=True,
            supports_checkpoints=True,
        )

    async def start(self, run: RunSpec) -> RunHandle:
        async with self._session_factory() as session:
            engaged, reason = await is_emergency_stop_engaged(session)
            if engaged:
                raise EmergencyStopActiveError(
                    f"Global emergency stop is engaged: {reason or 'halted'}"
                )

            agent = await session.get(Agent, run.agent_id)
            if agent is None or agent.organization_id != run.organization_id:
                raise KeyError(f"Agent {run.agent_id!r} not found in organization")

            ver_stmt = (
                select(AgentVersion)
                .where(
                    AgentVersion.agent_id == agent.id,
                    AgentVersion.version == agent.current_version,
                )
                .limit(1)
            )
            agent_ver = (await session.execute(ver_stmt)).scalar_one_or_none()

            org = await session.get(Organization, run.organization_id)
            effective_level = (
                run.autonomy_level
                if run.autonomy_level is not None
                else (
                    agent.autonomy_level
                    if agent.autonomy_level is not None
                    else (org.autonomy_level if org else get_settings().default_autonomy_level)
                )
            )

            clean_prompt = sanitize_untrusted_content(run.prompt)
            now = utc_now_iso()
            checkpoint: dict[str, Any] = {
                "step": 0,
                "tool_calls_used": 0,
                "working_prompt": clean_prompt,
                "action_history": [],
                "repairs_used": 0,
                "actor_id": run.actor_id,
            }
            run_row = Run(
                id=new_id("run"),
                organization_id=run.organization_id,
                agent_id=agent.id,
                agent_version_id=agent_ver.id if agent_ver else None,
                conversation_id=run.conversation_id,
                mission_id=run.mission_id,
                status="created",
                source_runtime=self.name,
                autonomy_level=effective_level,
                input_prompt=clean_prompt,
                checkpoint_json=json.dumps(checkpoint, ensure_ascii=False),
                created_at=now,
                updated_at=now,
            )
            session.add(run_row)
            await session.flush()

            await self._events.emit(
                session,
                organization_id=run.organization_id,
                run_id=run_row.id,
                agent_id=agent.id,
                event_type="run.created",
                payload={"autonomy_level": effective_level, "version_id": run_row.agent_version_id},
            )
            run_row.status = "started"
            await self._events.emit(
                session,
                organization_id=run.organization_id,
                run_id=run_row.id,
                agent_id=agent.id,
                event_type="run.started",
                payload={"agent_id": agent.id},
            )
            await self._events.emit(
                session,
                organization_id=run.organization_id,
                run_id=run_row.id,
                agent_id=agent.id,
                event_type="agent.started",
                payload={"name": agent.name},
            )
            await session.commit()
            run_id = run_row.id

        return await self._drive_loop(run_id)

    async def _drive_loop(self, run_id: str) -> RunHandle:
        async with self._session_factory() as session:
            run_row = await session.get(Run, run_id)
            if run_row is None:
                raise KeyError(f"Run {run_id!r} not found")
            agent = await session.get(Agent, run_row.agent_id)
            if agent is None:
                raise KeyError(f"Agent {run_row.agent_id!r} not found")

            connection: ModelConnection = await self._resolve_connection(
                session, run_row.organization_id, agent.connection_id
            )
            caps = await connection.capabilities()
            allowed_tools = set(json.loads(agent.tools_json))
            checkpoint: dict[str, Any] = json.loads(run_row.checkpoint_json)

            while int(checkpoint.get("step", 0)) < agent.max_steps:
                engaged, stop_reason = await is_emergency_stop_engaged(session)
                if engaged or run_row.status == "cancelled":
                    run_row.status = "cancelled"
                    run_row.error_message = stop_reason or "Run cancelled"
                    run_row.updated_at = utc_now_iso()
                    await self._events.emit(
                        session,
                        organization_id=run_row.organization_id,
                        run_id=run_row.id,
                        agent_id=agent.id,
                        event_type="run.cancelled",
                        payload={"reason": run_row.error_message},
                    )
                    await session.commit()
                    return RunHandle(run_id=run_row.id, status="cancelled", agent_id=agent.id)

                if run_row.status == "paused":
                    await session.commit()
                    return RunHandle(run_id=run_row.id, status="paused", agent_id=agent.id)

                step = int(checkpoint.get("step", 0)) + 1
                checkpoint["step"] = step
                working_prompt = str(checkpoint.get("working_prompt", run_row.input_prompt))

                try:
                    gen_result = await connection.generate(
                        GenerationRequest(
                            prompt=working_prompt,
                            idempotency_key=f"idem_{run_row.id}_{step}_{secrets.token_hex(4)}",
                            system_instructions=agent.instructions,
                        )
                    )
                except BridgeExecutionError as exc:
                    if exc.code == "USER_ACTION_REQUIRED":
                        run_row.status = "waiting_for_user"
                        checkpoint["step"] = step - 1
                        checkpoint["waiting_reason"] = str(exc)
                        run_row.checkpoint_json = json.dumps(checkpoint, ensure_ascii=False)
                        run_row.updated_at = utc_now_iso()
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="browser.waiting_for_user",
                            payload={"banner": "This agent needs you", "reason": str(exc)},
                        )
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="run.paused",
                            payload={"reason": "waiting_for_user"},
                        )
                        await session.commit()
                        return RunHandle(
                            run_id=run_row.id,
                            status="waiting_for_user",
                            agent_id=agent.id,
                        )
                    run_row.status = "failed"
                    run_row.error_message = f"{exc.code}: {exc}"
                    run_row.updated_at = utc_now_iso()
                    await self._events.emit(
                        session,
                        organization_id=run_row.organization_id,
                        run_id=run_row.id,
                        agent_id=agent.id,
                        event_type="run.failed",
                        payload={"error_code": exc.code, "message": str(exc)},
                    )
                    await session.commit()
                    return RunHandle(run_id=run_row.id, status="failed", agent_id=agent.id)

                clean_content = strip_chain_of_thought(gen_result.content)
                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="provider.response.received",
                    payload={
                        "connection_id": gen_result.connection_id,
                        "kind": gen_result.kind,
                        "duration_ms": gen_result.duration_ms,
                        "usage": gen_result.usage,
                        "used_fallback": gen_result.used_fallback,
                    },
                )

                tool_call: dict[str, Any] | None = None
                if caps.native_tool_calling == "supported" and gen_result.tool_calls:
                    tool_call = gen_result.tool_calls[0]
                elif caps.native_tool_calling != "supported":
                    parsed_call, malformed = _parse_text_action(clean_content)
                    if malformed:
                        repairs = int(checkpoint.get("repairs_used", 0)) + 1
                        checkpoint["repairs_used"] = repairs
                        if repairs <= self._max_repair_attempts:
                            checkpoint["working_prompt"] = (
                                f"{working_prompt}\nREPAIR: Emit valid JSON after ACTION:"
                            )
                            run_row.checkpoint_json = json.dumps(checkpoint, ensure_ascii=False)
                            continue
                        run_row.status = "failed"
                        run_row.error_message = "Malformed text action exceeded repair budget"
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="run.failed",
                            payload={"reason": run_row.error_message},
                        )
                        await session.commit()
                        return RunHandle(run_id=run_row.id, status="failed", agent_id=agent.id)
                    tool_call = parsed_call

                if tool_call is not None:
                    tool_name = str(tool_call["name"])
                    tool_args = dict(tool_call.get("arguments", {}))
                    sig = f"{tool_name}:{json.dumps(tool_args, sort_keys=True)}"
                    history: list[str] = list(checkpoint.get("action_history", []))
                    if sig in history:
                        run_row.status = "failed"
                        run_row.error_message = f"Loop detected: repeated action {tool_name}"
                        run_row.updated_at = utc_now_iso()
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="run.failed",
                            payload={"reason": "loop_detected", "tool": tool_name},
                        )
                        await session.commit()
                        return RunHandle(run_id=run_row.id, status="failed", agent_id=agent.id)

                    used_calls = int(checkpoint.get("tool_calls_used", 0)) + 1
                    if used_calls > agent.max_tool_calls:
                        run_row.status = "failed"
                        run_row.error_message = "Tool-call budget exceeded"
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="run.failed",
                            payload={"reason": "max_tool_calls_exceeded"},
                        )
                        await session.commit()
                        return RunHandle(run_id=run_row.id, status="failed", agent_id=agent.id)

                    await self._events.emit(
                        session,
                        organization_id=run_row.organization_id,
                        run_id=run_row.id,
                        agent_id=agent.id,
                        event_type="tool.execution.started",
                        payload={"tool": tool_name, "arguments": tool_args},
                    )
                    outcome = await self._gateway.execute_or_gate(
                        session,
                        organization_id=run_row.organization_id,
                        agent_id=agent.id,
                        allowed_tools=allowed_tools,
                        autonomy_level=run_row.autonomy_level,
                        tool_name=tool_name,
                        arguments=tool_args,
                        run_id=run_row.id,
                        actor_id=checkpoint.get("actor_id"),
                    )

                    if outcome.status == "approval_required":
                        approval = Approval(
                            id=new_id("apr"),
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            tool_name=tool_name,
                            action_type="tool_call",
                            arguments_json=json.dumps(tool_args, ensure_ascii=False),
                            status="pending",
                            reason=outcome.reason,
                            created_at=utc_now_iso(),
                        )
                        session.add(approval)
                        checkpoint["pending_tool"] = {
                            "approval_id": approval.id,
                            "name": tool_name,
                            "arguments": tool_args,
                        }
                        run_row.status = "awaiting_approval"
                        run_row.checkpoint_json = json.dumps(checkpoint, ensure_ascii=False)
                        run_row.updated_at = utc_now_iso()
                        if run_row.conversation_id:
                            session.add(
                                Message(
                                    id=new_id("msg"),
                                    organization_id=run_row.organization_id,
                                    conversation_id=run_row.conversation_id,
                                    run_id=run_row.id,
                                    role="assistant",
                                    content=f"Requesting approval to execute tool '{tool_name}'.",
                                    created_at=utc_now_iso(),
                                )
                            )
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="agent.stream",
                            payload={
                                "delta": f"Requesting human approval for tool '{tool_name}'.",
                            },
                        )
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="approval.requested",
                            payload={
                                "approval_id": approval.id,
                                "tool": tool_name,
                                "arguments": tool_args,
                                "reason": outcome.reason,
                            },
                        )
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="run.paused",
                            payload={"reason": "awaiting_approval", "approval_id": approval.id},
                        )
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="checkpoint.created",
                            payload={"step": step},
                        )
                        await session.commit()
                        return RunHandle(
                            run_id=run_row.id,
                            status="awaiting_approval",
                            agent_id=agent.id,
                            pending_approval_id=approval.id,
                        )

                    if outcome.status == "denied":
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="tool.execution.failed",
                            payload={"tool": tool_name, "reason": outcome.reason},
                        )
                        run_row.status = "failed"
                        run_row.error_message = outcome.reason
                        await self._events.emit(
                            session,
                            organization_id=run_row.organization_id,
                            run_id=run_row.id,
                            agent_id=agent.id,
                            event_type="run.failed",
                            payload={"reason": outcome.reason},
                        )
                        await session.commit()
                        return RunHandle(run_id=run_row.id, status="failed", agent_id=agent.id)

                    tool_output = outcome.output or ""
                    history.append(sig)
                    checkpoint["action_history"] = history
                    checkpoint["tool_calls_used"] = used_calls
                    checkpoint["working_prompt"] = (
                        f"{run_row.input_prompt}\nOBSERVATION: {tool_output}"
                    )
                    run_row.checkpoint_json = json.dumps(checkpoint, ensure_ascii=False)

                    if run_row.conversation_id:
                        session.add(
                            Message(
                                id=new_id("msg"),
                                organization_id=run_row.organization_id,
                                conversation_id=run_row.conversation_id,
                                run_id=run_row.id,
                                role="tool",
                                content=tool_output,
                                tool_name=tool_name,
                                created_at=utc_now_iso(),
                            )
                        )
                    await self._events.emit(
                        session,
                        organization_id=run_row.organization_id,
                        run_id=run_row.id,
                        agent_id=agent.id,
                        event_type="tool.execution.completed",
                        payload={"tool": tool_name, "output": tool_output},
                    )
                    await self._events.emit(
                        session,
                        organization_id=run_row.organization_id,
                        run_id=run_row.id,
                        agent_id=agent.id,
                        event_type="checkpoint.created",
                        payload={"step": step},
                    )
                    await session.flush()
                    continue

                # Final response reached.
                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="agent.stream",
                    payload={"delta": clean_content},
                )
                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="agent.message",
                    payload={"content": clean_content},
                )
                if run_row.conversation_id:
                    session.add(
                        Message(
                            id=new_id("msg"),
                            organization_id=run_row.organization_id,
                            conversation_id=run_row.conversation_id,
                            run_id=run_row.id,
                            role="assistant",
                            content=clean_content,
                            created_at=utc_now_iso(),
                        )
                    )
                run_row.output_text = clean_content
                run_row.status = "completed"
                run_row.checkpoint_json = json.dumps(checkpoint, ensure_ascii=False)
                run_row.updated_at = utc_now_iso()
                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="agent.completed",
                    payload={"steps": step},
                )
                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="run.completed",
                    payload={"output_length": len(clean_content)},
                )
                await session.commit()
                return RunHandle(
                    run_id=run_row.id,
                    status="completed",
                    agent_id=agent.id,
                    output_text=clean_content,
                )

            run_row.status = "failed"
            run_row.error_message = f"Exceeded max_steps ({agent.max_steps})"
            run_row.updated_at = utc_now_iso()
            await self._events.emit(
                session,
                organization_id=run_row.organization_id,
                run_id=run_row.id,
                agent_id=agent.id,
                event_type="run.failed",
                payload={"reason": "max_steps_exceeded"},
            )
            await session.commit()
            return RunHandle(run_id=run_row.id, status="failed", agent_id=agent.id)

    async def cancel(self, run_id: str) -> None:
        async with self._session_factory() as session:
            run_row = await session.get(Run, run_id)
            if run_row is None:
                raise KeyError(f"Run {run_id!r} not found")
            run_row.status = "cancelled"
            run_row.updated_at = utc_now_iso()
            await self._events.emit(
                session,
                organization_id=run_row.organization_id,
                run_id=run_row.id,
                agent_id=run_row.agent_id,
                event_type="run.cancelled",
                payload={"reason": "user_cancelled"},
            )
            await session.commit()

    async def pause(self, run_id: str) -> None:
        async with self._session_factory() as session:
            run_row = await session.get(Run, run_id)
            if run_row is None:
                raise KeyError(f"Run {run_id!r} not found")
            run_row.status = "paused"
            run_row.updated_at = utc_now_iso()
            await self._events.emit(
                session,
                organization_id=run_row.organization_id,
                run_id=run_row.id,
                agent_id=run_row.agent_id,
                event_type="run.paused",
                payload={"reason": "owner_paused"},
            )
            await session.commit()

    async def resume(self, run_id: str, input: dict[str, Any] | None = None) -> None:
        resume_input = input or {}
        async with self._session_factory() as session:
            engaged, reason = await is_emergency_stop_engaged(session)
            if engaged:
                raise EmergencyStopActiveError(
                    f"Cannot resume while emergency stop is engaged: {reason}"
                )

            run_row = await session.get(Run, run_id)
            if run_row is None:
                raise KeyError(f"Run {run_id!r} not found")
            agent = await session.get(Agent, run_row.agent_id)
            if agent is None:
                raise KeyError(f"Agent {run_row.agent_id!r} not found")

            checkpoint: dict[str, Any] = json.loads(run_row.checkpoint_json)
            was_waiting_browser = run_row.status == "waiting_for_user"

            if "approval_decision" in resume_input and checkpoint.get("pending_tool"):
                pending = checkpoint.pop("pending_tool")
                decision = str(resume_input["approval_decision"])
                tool_name = str(pending["name"])
                tool_args = dict(pending["arguments"])
                if decision != "approved":
                    run_row.status = "cancelled"
                    run_row.error_message = "Tool call approval rejected"
                    run_row.checkpoint_json = json.dumps(checkpoint, ensure_ascii=False)
                    run_row.updated_at = utc_now_iso()
                    await self._events.emit(
                        session,
                        organization_id=run_row.organization_id,
                        run_id=run_row.id,
                        agent_id=agent.id,
                        event_type="approval.rejected",
                        payload={"tool": tool_name},
                    )
                    await self._events.emit(
                        session,
                        organization_id=run_row.organization_id,
                        run_id=run_row.id,
                        agent_id=agent.id,
                        event_type="run.cancelled",
                        payload={"reason": "approval_rejected"},
                    )
                    await session.commit()
                    return

                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="approval.approved",
                    payload={"tool": tool_name},
                )
                allowed_tools = set(json.loads(agent.tools_json))
                outcome = await self._gateway.execute_or_gate(
                    session,
                    organization_id=run_row.organization_id,
                    agent_id=agent.id,
                    allowed_tools=allowed_tools,
                    autonomy_level=run_row.autonomy_level,
                    tool_name=tool_name,
                    arguments=tool_args,
                    run_id=run_row.id,
                    actor_id=resume_input.get("actor_id"),
                    approved_override=True,
                )
                tool_output = outcome.output or ""
                checkpoint["tool_calls_used"] = int(checkpoint.get("tool_calls_used", 0)) + 1
                checkpoint["working_prompt"] = f"{run_row.input_prompt}\nOBSERVATION: {tool_output}"
                if run_row.conversation_id:
                    session.add(
                        Message(
                            id=new_id("msg"),
                            organization_id=run_row.organization_id,
                            conversation_id=run_row.conversation_id,
                            run_id=run_row.id,
                            role="tool",
                            content=tool_output,
                            tool_name=tool_name,
                            created_at=utc_now_iso(),
                        )
                    )
                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="tool.execution.completed",
                    payload={"tool": tool_name, "output": tool_output},
                )

            if was_waiting_browser:
                checkpoint.pop("waiting_reason", None)
                checkpoint["working_prompt"] = working_without_verify(
                    str(checkpoint.get("working_prompt", run_row.input_prompt))
                )
                await self._events.emit(
                    session,
                    organization_id=run_row.organization_id,
                    run_id=run_row.id,
                    agent_id=agent.id,
                    event_type="browser.resumed",
                    payload={"status": "resumed"},
                )

            run_row.status = "resumed"
            run_row.checkpoint_json = json.dumps(checkpoint, ensure_ascii=False)
            run_row.updated_at = utc_now_iso()
            await self._events.emit(
                session,
                organization_id=run_row.organization_id,
                run_id=run_row.id,
                agent_id=agent.id,
                event_type="run.resumed",
                payload={"resumed_from_checkpoint": True},
            )
            await session.commit()

        await self._drive_loop(run_id)

    async def get_state(self, run_id: str) -> RunState:
        async with self._session_factory() as session:
            run_row = await session.get(Run, run_id)
            if run_row is None:
                raise KeyError(f"Run {run_id!r} not found")
            cp: dict[str, Any] = json.loads(run_row.checkpoint_json)
            return RunState(
                run_id=run_row.id,
                status=run_row.status,
                step=int(cp.get("step", 0)),
                tool_calls_used=int(cp.get("tool_calls_used", 0)),
                output_text=run_row.output_text,
                checkpoint=cp,
            )


def working_without_verify(prompt: str) -> str:
    return prompt.replace("[VERIFY_REQUIRED]", "").strip() or "Resumed browser prompt"
