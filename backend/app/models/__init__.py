"""SQLAlchemy 2.0 ORM models for NEXUS AGENT OS (SQLite WAL + PostgreSQL compatible)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.db import Base


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    """Generate a prefixed collision-resistant identifier."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("org"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    autonomy_level: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("usr"))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), default="Owner", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class OrganizationMember(Base):
    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_member_org_user"),
        Index("ix_org_members_org", "organization_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("mem"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), default="owner", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("ses"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    expires_at: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Credential(Base):
    __tablename__ = "credentials"
    __table_args__ = (Index("ix_credentials_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("crd"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    credential_ref: Mapped[str | None] = mapped_column(String(160), nullable=True)
    encrypted_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class ProviderConnection(Base):
    __tablename__ = "provider_connections"
    __table_args__ = (Index("ix_provider_connections_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("conn"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_instance: Mapped[str] = mapped_column(String(120), default="mock", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    config_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    credential_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True
    )
    fallback_connection_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    terms_acknowledged_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    terms_acknowledged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class BrowserDevice(Base):
    __tablename__ = "browser_devices"
    __table_args__ = (Index("ix_browser_devices_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("dev"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), default="Browser Profile", nullable=False)
    credential_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    userscript_version: Mapped[str] = mapped_column(String(32), default="1.0.0", nullable=False)
    state: Mapped[str] = mapped_column(String(40), default="READY", nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_seen_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class BrowserSession(Base):
    __tablename__ = "browser_sessions"
    __table_args__ = (Index("ix_browser_sessions_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("bses"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    device_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("browser_devices.id", ondelete="CASCADE"), nullable=False
    )
    profile_name: Mapped[str] = mapped_column(String(120), default="default", nullable=False)
    tab_id: Mapped[str] = mapped_column(String(120), default="tab-1", nullable=False)
    provider: Mapped[str] = mapped_column(String(80), default="mock", nullable=False)
    state: Mapped[str] = mapped_column(String(40), default="READY", nullable=False)
    agent_page_state: Mapped[str] = mapped_column(String(40), default="ready", nullable=False)
    url: Mapped[str] = mapped_column(String(512), default="http://mock.local/chat", nullable=False)
    title: Mapped[str] = mapped_column(String(255), default="Mock AI Provider", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class ProviderAdapter(Base):
    __tablename__ = "provider_adapters"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "provider", "version", name="uq_adapter_org_provider_ver"
        ),
        Index("ix_provider_adapters_org", "organization_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("adp"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    yaml_content: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = (Index("ix_agents_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("agent"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[str] = mapped_column(String(120), default="assistant", nullable=False)
    instructions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    runtime: Mapped[str] = mapped_column(String(40), default="native", nullable=False)
    connection_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tools_json: Mapped[str] = mapped_column(
        Text,
        default='["calculator","current_time","http_get","knowledge_search","workspace_note"]',
        nullable=False,
    )
    max_steps: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    max_tool_calls: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    autonomy_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avatar_color: Mapped[str] = mapped_column(String(32), default="--nx-accent", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class AgentVersion(Base):
    __tablename__ = "agent_versions"
    __table_args__ = (
        UniqueConstraint("agent_id", "version", name="uq_agent_version_num"),
        Index("ix_agent_versions_org", "organization_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("aver"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("conv"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), default="Default Conversation", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_org", "organization_id"),
        Index("ix_messages_conv", "conversation_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("msg"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (Index("ix_runs_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("run"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mission_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="created", nullable=False)
    source_runtime: Mapped[str] = mapped_column(String(40), default="native", nullable=False)
    autonomy_level: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    input_prompt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    output_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    checkpoint_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_events_run_sequence"),
        Index("ix_events_org", "organization_id"),
        Index("ix_events_run", "run_id"),
    )

    event_id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: new_id("evt")
    )
    event_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=True
    )
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    correlation_id: Mapped[str] = mapped_column(
        String(64), default=lambda: new_id("cor"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    source_runtime: Mapped[str] = mapped_column(String(40), default="native", nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)

    @property
    def payload(self) -> dict[str, Any]:
        loaded = json.loads(self.payload_json)
        return loaded if isinstance(loaded, dict) else {}


class ToolDefinition(Base):
    __tablename__ = "tool_definitions"
    __table_args__ = (
        UniqueConstraint("organization_id", "slug", name="uq_tool_def_org_slug"),
        Index("ix_tool_defs_org", "organization_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("tol"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="builtin", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        Index("ix_approvals_org", "organization_id"),
        Index("ix_approvals_run", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("apr"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=True
    )
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), default="tool_call", nullable=False)
    arguments_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class ActionPolicy(Base):
    __tablename__ = "action_policies"
    __table_args__ = (Index("ix_action_policies_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("pol"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    autonomy_level: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    rules_json: Mapped[str] = mapped_column(Text, nullable=False)
    host_execution_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("aud"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(40), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (Index("ix_missions_org", "organization_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("msn"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    directive: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="created", nullable=False)
    assumptions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    warnings_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    report_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class MissionTask(Base):
    __tablename__ = "mission_tasks"
    __table_args__ = (
        Index("ix_mission_tasks_org", "organization_id"),
        Index("ix_mission_tasks_mission", "mission_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("tsk"))
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    mission_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("missions.id", ondelete="CASCADE"), nullable=False
    )
    manifest_task_id: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    assignee: Mapped[str] = mapped_column(String(80), default="unassigned", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="ready", nullable=False)
    dependencies_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    replan_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_verdict_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)


class SystemState(Base):
    __tablename__ = "system_states"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso, nullable=False)
