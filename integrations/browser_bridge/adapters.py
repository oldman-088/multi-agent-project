"""Declarative YAML provider adapters, schema validation, self-repair, and rollback."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jsonschema
import yaml

ADAPTER_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["provider", "selectors", "stop_selectors", "completion", "capabilities"],
    "additionalProperties": False,
    "properties": {
        "provider": {"type": "string", "minLength": 1},
        "origins": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
        },
        "selectors": {
            "type": "object",
            "required": [
                "input",
                "send",
                "stop",
                "reply_container",
                "generating_indicator",
            ],
            "properties": {
                "input": {"type": "string", "minLength": 1},
                "send": {"type": "string", "minLength": 1},
                "stop": {"type": "string", "minLength": 1},
                "reply_container": {"type": "string", "minLength": 1},
                "generating_indicator": {"type": "string", "minLength": 1},
                "keep_working_button": {"type": "string"},
                "pr_button": {"type": "string"},
                "repository_selector": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "stop_selectors": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "minLength": 1},
        },
        "completion": {
            "type": "object",
            "required": ["stable_ms", "timeout_ms"],
            "properties": {
                "stable_ms": {"type": "integer", "minimum": 50},
                "timeout_ms": {"type": "integer", "minimum": 500},
            },
            "additionalProperties": False,
        },
        "capabilities": {
            "type": "object",
            "required": ["streaming", "agent_mode", "usage_reporting"],
            "properties": {
                "streaming": {
                    "type": "string",
                    "enum": ["supported", "partial", "unsupported", "not_verified"],
                },
                "agent_mode": {
                    "type": "string",
                    "enum": ["supported", "partial", "unsupported", "not_verified"],
                },
                "usage_reporting": {
                    "type": "string",
                    "enum": ["unsupported"],
                },
            },
            "additionalProperties": True,
        },
    },
}

DEFAULT_MOCK_ADAPTER_YAML = """provider: mock
origins:
  - http://mock.local
  - http://127.0.0.1:3000
  - http://localhost:3000
selectors:
  input: "#prompt-textarea"
  send: "#send-button"
  stop: "#stop-button"
  reply_container: ".assistant-reply"
  generating_indicator: ".generating-spinner"
  keep_working_button: "#keep-working-btn"
  pr_button: "#create-pr-btn"
  repository_selector: "#repo-select"
stop_selectors:
  - ".captcha-challenge"
  - ".manual-verification-wall"
  - ".login-wall"
completion:
  stable_ms: 250
  timeout_ms: 30000
capabilities:
  streaming: supported
  agent_mode: supported
  usage_reporting: unsupported
"""

DEFAULT_GENERIC_ADAPTER_YAML = """provider: generic
origins:
  - http://127.0.0.1:3000
selectors:
  input: "textarea"
  send: "button[type='submit']"
  stop: "button[data-action='stop']"
  reply_container: "[data-role='assistant']"
  generating_indicator: "[data-state='generating']"
stop_selectors:
  - "iframe[src*='captcha']"
  - "[data-verification='required']"
completion:
  stable_ms: 400
  timeout_ms: 45000
capabilities:
  streaming: partial
  agent_mode: unsupported
  usage_reporting: unsupported
"""


class AdapterValidationError(ValueError):
    """Raised when an adapter YAML document fails schema validation."""


@dataclass(frozen=True)
class AdapterVersionRecord:
    """Immutable versioned adapter entry supporting self-repair and rollback."""

    provider: str
    version: int
    yaml_content: str
    parsed: dict[str, Any]


def validate_adapter_yaml(yaml_content: str) -> dict[str, Any]:
    """Parse and validate a declarative provider adapter YAML document."""
    try:
        loaded = yaml.safe_load(yaml_content)
    except yaml.YAMLError as exc:
        raise AdapterValidationError(f"Invalid adapter YAML: {exc}") from exc
    if not isinstance(loaded, dict):
        raise AdapterValidationError("Adapter YAML root must be a mapping")
    try:
        jsonschema.validate(instance=loaded, schema=ADAPTER_JSON_SCHEMA)
    except jsonschema.ValidationError as exc:
        raise AdapterValidationError(f"Adapter schema validation failed: {exc.message}") from exc
    return loaded


class AdapterRegistry:
    """Versioned registry of declarative provider adapters with live selector test & rollback."""

    def __init__(self) -> None:
        self._versions: dict[str, list[AdapterVersionRecord]] = {}
        self._active_index: dict[str, int] = {}
        self.register("mock", DEFAULT_MOCK_ADAPTER_YAML)
        self.register("generic", DEFAULT_GENERIC_ADAPTER_YAML)

    def register(self, provider: str, yaml_content: str) -> AdapterVersionRecord:
        parsed = validate_adapter_yaml(yaml_content)
        if parsed["provider"] != provider:
            raise AdapterValidationError(
                f"Adapter provider mismatch: expected {provider!r}, got {parsed['provider']!r}"
            )
        history = self._versions.setdefault(provider, [])
        record = AdapterVersionRecord(
            provider=provider,
            version=len(history) + 1,
            yaml_content=yaml_content,
            parsed=parsed,
        )
        history.append(record)
        self._active_index[provider] = len(history) - 1
        return record

    def get_active(self, provider: str) -> AdapterVersionRecord:
        if provider not in self._versions:
            raise KeyError(f"Unknown adapter provider: {provider}")
        idx = self._active_index[provider]
        return self._versions[provider][idx]

    def list_versions(self, provider: str) -> list[AdapterVersionRecord]:
        return list(self._versions.get(provider, []))

    def run_selector_test(
        self,
        provider: str,
        dom_selectors: set[str],
        *,
        candidate_yaml: str | None = None,
    ) -> dict[str, bool]:
        parsed = (
            validate_adapter_yaml(candidate_yaml)
            if candidate_yaml is not None
            else self.get_active(provider).parsed
        )
        selectors: dict[str, str] = parsed["selectors"]
        return {name: (css in dom_selectors) for name, css in selectors.items() if css}

    def auto_repair(
        self,
        provider: str,
        proposed_yaml: str,
        live_dom_selectors: set[str],
    ) -> AdapterVersionRecord:
        """Apply a repaired adapter YAML only when every selector passes ``selector_test``."""
        results = self.run_selector_test(provider, live_dom_selectors, candidate_yaml=proposed_yaml)
        failed = [name for name, ok in results.items() if not ok]
        if failed:
            raise AdapterValidationError(
                f"Proposed adapter failed selector_test for selector(s): {failed}"
            )
        return self.register(provider, proposed_yaml)

    def rollback(self, provider: str, target_version: int | None = None) -> AdapterVersionRecord:
        history = self._versions.get(provider, [])
        if len(history) < 2 and target_version is None:
            raise AdapterValidationError(f"No previous version to roll back for {provider!r}")
        if target_version is None:
            new_idx = max(0, self._active_index[provider] - 1)
        else:
            matches = [i for i, rec in enumerate(history) if rec.version == target_version]
            if not matches:
                raise AdapterValidationError(
                    f"Version {target_version} does not exist for {provider!r}"
                )
            new_idx = matches[0]
        self._active_index[provider] = new_idx
        return history[new_idx]
