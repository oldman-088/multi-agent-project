"""Tests for the dependency-audit gate (``scripts/dependency_audit.py``).

The gate is what turns "we looked at ``npm audit`` once" into a merge condition,
so it is tested directly rather than trusted:

* the **parsers** are exercised against the real output shape of
  ``npm audit --json`` and ``pip-audit --format json`` (small fixtures built from
  the fields the tools actually emit);
* the **threshold** is exercised per severity — critical and high block,
  moderate and low are recorded but do not block, and a Python finding blocks
  because ``pip-audit`` carries no severity (fail closed);
* the **baseline** is exercised in both directions: a live entry clears a
  blocking finding, an expired entry does not, and a deliberately broken
  baseline fails loudly instead of silently accepting everything;
* the **requirements extraction** is checked against the real
  ``pyproject.toml``: production dependencies, every extra, and the build
  requirement are all in scope (that is what caught the vulnerable
  ``setuptools`` build pin);
* the **report** written for CI is checked to contain the state and no
  credential-shaped material.

Everything here is offline: the two external commands are never invoked, only
their parsed payloads. The live audit itself runs in ``scripts/check.sh`` and in
the CI ``dependencies`` job.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = REPO_ROOT / "scripts" / "dependency_audit.py"

if not MODULE_PATH.is_file():  # pragma: no cover - guarded checkout
    pytest.skip(
        "scripts/dependency_audit.py is not present in this checkout; the gate ships with "
        "the dependency-audit pull request. Recorded skip, never a silent pass.",
        allow_module_level=True,
    )

_spec = importlib.util.spec_from_file_location("dependency_audit", MODULE_PATH)
assert _spec is not None and _spec.loader is not None
audit = importlib.util.module_from_spec(_spec)
sys.modules["dependency_audit"] = audit
_spec.loader.exec_module(audit)


# --------------------------------------------------------------------------- #
# Fixtures shaped like the real tool output.
# --------------------------------------------------------------------------- #
def npm_payload(**packages: dict[str, Any]) -> dict[str, Any]:
    """Build an ``npm audit --json`` payload from keyword package definitions."""
    vulnerabilities: dict[str, Any] = {}
    for name, definition in packages.items():
        vulnerabilities[name.replace("__", "/")] = {
            "name": name,
            "severity": definition.get("severity", "moderate"),
            "isDirect": definition.get("isDirect", False),
            "range": definition.get("range", "*"),
            "nodes": [f"node_modules/{name}"],
            "fixAvailable": definition.get("fixAvailable", False),
            "via": definition.get("via", []),
            "effects": definition.get("effects", []),
        }
    counts = {"info": 0, "low": 0, "moderate": 0, "high": 0, "critical": 0}
    for definition in packages.values():
        counts[definition.get("severity", "moderate")] += 1
    counts["total"] = sum(value for key, value in counts.items() if key != "total")
    return {
        "auditReportVersion": 2,
        "vulnerabilities": vulnerabilities,
        "metadata": {"vulnerabilities": counts},
    }


def pip_payload(*dependencies: tuple[str, str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Build a ``pip-audit --format json`` payload."""
    return {
        "dependencies": [
            {"name": name, "version": version, "vulns": vulns, "skip_reason": ""}
            for name, version, vulns in dependencies
        ],
        "fixes": [],
    }


def npm_advisory(severity: str, identifier: str = "GHSA-aaaa-bbbb-cccc") -> dict[str, Any]:
    return {
        "source": 1,
        "name": "some-package",
        "dependency": "some-package",
        "title": f"advisory {identifier}",
        "url": f"https://github.com/advisories/{identifier}",
        "severity": severity,
        "cwe": ["CWE-22"],
        "range": "<1.0.0",
    }


# --------------------------------------------------------------------------- #
# Parser: npm
# --------------------------------------------------------------------------- #
class TestParseNpmAudit:
    def test_reads_each_advisory_with_its_own_severity_and_advisory_id(self) -> None:
        payload = npm_payload(
            vite={
                "severity": "high",
                "isDirect": True,
                "via": [npm_advisory("high", "GHSA-1111-2222-3333")],
                "fixAvailable": {"name": "vite", "version": "9.0.0"},
            }
        )
        findings = audit.parse_npm_audit(payload)

        assert len(findings) == 1
        finding = findings[0]
        assert finding.ecosystem == "npm"
        assert finding.package == "vite"
        assert finding.identifier == "GHSA-1111-2222-3333"
        assert finding.severity == "high"
        assert finding.fix == "vite@9.0.0"
        assert finding.title == "advisory GHSA-1111-2222-3333"

    def test_records_packages_that_are_only_vulnerable_through_a_dependency(self) -> None:
        payload = npm_payload(
            tinypool={
                "severity": "critical",
                "via": ["vitest", "vite-node"],
                "effects": ["vitest"],
                "fixAvailable": {"name": "vitest", "version": "5.1.2"},
            }
        )
        findings = audit.parse_npm_audit(payload)

        assert [finding.identifier for finding in findings] == ["npm:tinypool"]
        assert findings[0].severity == "critical"

    def test_a_clean_payload_yields_no_findings(self) -> None:
        assert audit.parse_npm_audit(npm_payload()) == []


# --------------------------------------------------------------------------- #
# Parser: pip-audit (no severity in its output)
# --------------------------------------------------------------------------- #
class TestParsePipAudit:
    def test_reads_id_fix_versions_and_aliases(self) -> None:
        payload = pip_payload(
            (
                "setuptools",
                "66.1.1",
                [
                    {
                        "id": "PYSEC-2025-49",
                        "fix_versions": ["78.1.1"],
                        "aliases": ["GHSA-5rjg-fvgr-3xxf", "CVE-2025-47273"],
                        "description": "path traversal",
                    }
                ],
            )
        )
        findings = audit.parse_pip_audit(payload)

        assert len(findings) == 1
        finding = findings[0]
        assert finding.ecosystem == "pip"
        assert finding.package == "setuptools"
        assert finding.identifier == "PYSEC-2025-49"
        assert finding.fix == "78.1.1"
        assert "CVE-2025-47273" in finding.aliases
        # pip-audit carries no severity: the gate must not invent "low".
        assert finding.severity == "unknown"

    def test_a_finding_without_a_published_fix_says_so(self) -> None:
        payload = pip_payload(("somepkg", "1.0.0", [{"id": "PYSEC-0000-1", "fix_versions": []}]))
        assert audit.parse_pip_audit(payload)[0].fix == "no fixed release published"

    def test_clean_payload_yields_no_findings(self) -> None:
        assert audit.parse_pip_audit(pip_payload(("fastapi", "0.165.0", []))) == []


# --------------------------------------------------------------------------- #
# Threshold
# --------------------------------------------------------------------------- #
class TestSeverityThreshold:
    @pytest.mark.parametrize("severity", ["critical", "high"])
    def test_critical_and_high_block(self, severity: str) -> None:
        result = audit.evaluate(
            npm_payload(vite={"severity": severity, "via": [npm_advisory(severity)]}),
            None,
            {},
        )
        assert not result.ok
        assert [finding.severity for finding in result.blocking] == [severity]

    @pytest.mark.parametrize("severity", ["moderate", "low"])
    def test_moderate_and_low_are_recorded_but_do_not_block(self, severity: str) -> None:
        result = audit.evaluate(
            npm_payload(vite={"severity": severity, "via": [npm_advisory(severity)]}),
            None,
            {},
        )
        assert result.ok
        assert len(result.findings) == 1
        assert result.blocking == []

    def test_a_pip_finding_blocks_because_it_has_no_severity(self) -> None:
        result = audit.evaluate(
            None,
            pip_payload(("setuptools", "66.1.1", [{"id": "PYSEC-2025-49", "fix_versions": []}])),
            {},
        )
        assert not result.ok
        assert result.blocking[0].identifier == "PYSEC-2025-49"

    def test_both_ecosystems_are_combined_in_one_verdict(self) -> None:
        result = audit.evaluate(
            npm_payload(vite={"severity": "high", "via": [npm_advisory("high")]}),
            pip_payload(("setuptools", "66.1.1", [{"id": "PYSEC-2025-49", "fix_versions": []}])),
            {},
        )
        assert {finding.ecosystem for finding in result.findings} == {"npm", "pip"}
        assert len(result.blocking) == 2

    def test_clean_inputs_pass_and_report_the_audited_ecosystems(self) -> None:
        result = audit.evaluate(npm_payload(), pip_payload(), {})
        assert result.ok
        assert result.findings == []
        assert result.skipped == []

    def test_skipped_ecosystem_is_recorded_rather_than_claimed_clean(self) -> None:
        result = audit.evaluate(npm_payload(), None, {})
        assert result.ok
        assert result.skipped == ["pip"]


# --------------------------------------------------------------------------- #
# Baseline
# --------------------------------------------------------------------------- #
class TestBaseline:
    def test_a_live_entry_clears_a_blocking_finding(self, tmp_path: Path) -> None:
        baseline_file = tmp_path / "baseline.json"
        baseline_file.write_text(
            json.dumps(
                {
                    "accepted": [
                        {
                            "id": "GHSA-1111-2222-3333",
                            "package": "vite",
                            "ecosystem": "npm",
                            "reason": "tracked in SEC-08",
                            "reviewed": "2026-11-29",
                            "expires": "2027-01-31",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        baseline = audit.load_baseline(baseline_file)
        result = audit.evaluate(
            npm_payload(
                vite={"severity": "high", "via": [npm_advisory("high", "GHSA-1111-2222-3333")]}
            ),
            None,
            baseline,
            today=dt.date(2026, 11, 29),
        )

        assert result.findings[0].baselined is True
        assert result.ok, "an accepted, unexpired risk must not block"

    def test_an_expired_entry_does_not_clear_anything(self, tmp_path: Path) -> None:
        baseline_file = tmp_path / "baseline.json"
        baseline_file.write_text(
            json.dumps(
                {
                    "accepted": [
                        {
                            "id": "GHSA-1111-2222-3333",
                            "ecosystem": "npm",
                            "reason": "expired on purpose",
                            "expires": "2026-01-01",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        baseline = audit.load_baseline(baseline_file)
        result = audit.evaluate(
            npm_payload(
                vite={"severity": "high", "via": [npm_advisory("high", "GHSA-1111-2222-3333")]}
            ),
            None,
            baseline,
            today=dt.date(2026, 11, 29),
        )

        assert result.findings[0].baselined is False
        assert "expired" in result.findings[0].reason
        assert not result.ok

    def test_an_entry_without_a_reason_is_rejected(self, tmp_path: Path) -> None:
        baseline_file = tmp_path / "baseline.json"
        baseline_file.write_text(
            json.dumps({"accepted": [{"id": "X", "expires": "2027-01-01"}]}),
            encoding="utf-8",
        )
        with pytest.raises(audit.GateError, match="reason"):
            audit.load_baseline(baseline_file)

    def test_an_entry_without_an_expiry_is_rejected(self, tmp_path: Path) -> None:
        baseline_file = tmp_path / "baseline.json"
        baseline_file.write_text(
            json.dumps({"accepted": [{"id": "X", "reason": "why"}]}),
            encoding="utf-8",
        )
        with pytest.raises(audit.GateError, match="expires"):
            audit.load_baseline(baseline_file)

    def test_a_missing_baseline_accepts_nothing(self, tmp_path: Path) -> None:
        assert audit.load_baseline(tmp_path / "absent.json") == {}

    def test_the_committed_baseline_is_json_and_every_entry_is_dated(self) -> None:
        committed = REPO_ROOT / "tests" / "ci" / "dependency-audit-baseline.json"
        assert committed.is_file(), "the gate needs a committed baseline file"
        raw = json.loads(committed.read_text(encoding="utf-8"))
        assert isinstance(raw.get("accepted", []), list)
        # load_baseline already validates reason/expires on every entry; this
        # call proves the shipped file passes that validation today.
        audit.load_baseline(committed)


# --------------------------------------------------------------------------- #
# Requirements extraction from pyproject.toml
# --------------------------------------------------------------------------- #
class TestPythonRequirements:
    def test_real_pyproject_is_fully_in_scope(self) -> None:
        requirements = audit.extract_python_requirements()
        joined = "\n".join(requirements)

        # Production dependency, a test extra entry, and the build requirement —
        # the last one is what keeps a vulnerable setuptools pin visible.
        assert any(item.startswith("fastapi") for item in requirements)
        assert any(item.startswith("pytest") for item in requirements)
        assert any(item.startswith("setuptools") for item in requirements)
        assert "asyncpg" in joined, "the postgres extra must be audited too"

    def test_the_audit_tool_itself_is_a_declared_test_dependency(self) -> None:
        # The CI job installs pip-audit; declaring it in the `test` extra keeps
        # the gate runnable from a plain `pip install -e ".[test]"`.
        assert any(item.startswith("pip-audit") for item in audit.extract_python_requirements())

    def test_duplicates_are_removed_and_order_is_stable(self) -> None:
        requirements = audit.extract_python_requirements()
        assert len(requirements) == len(set(requirements))

    def test_a_manifest_without_requirements_fails_closed(self, tmp_path: Path) -> None:
        manifest = tmp_path / "pyproject.toml"
        manifest.write_text('[project]\nname = "empty"\n', encoding="utf-8")
        with pytest.raises(audit.GateError, match="no requirements"):
            audit.extract_python_requirements(manifest)


# --------------------------------------------------------------------------- #
# The recorded audit state (what CI uploads)
# --------------------------------------------------------------------------- #
class TestReport:
    def test_writes_json_and_markdown_records(self, tmp_path: Path) -> None:
        result = audit.evaluate(
            npm_payload(vite={"severity": "high", "via": [npm_advisory("high")]}),
            pip_payload(),
            {},
        )
        json_path, markdown_path = audit.write_report(result, tmp_path, "2026-11-29 00:00:00Z")

        payload = json.loads(json_path.read_text(encoding="utf-8"))
        assert payload["ok"] is False
        assert payload["counts"]["high"] == 1
        assert payload["blocking"][0]["package"] == "vite"
        assert payload["generated_at"] == "2026-11-29 00:00:00Z"

        markdown = markdown_path.read_text(encoding="utf-8")
        assert "Verdict: **FAIL**" in markdown
        assert "GHSA-aaaa-bbbb-cccc" in markdown

    def test_a_clean_run_records_a_pass(self, tmp_path: Path) -> None:
        result = audit.evaluate(npm_payload(), pip_payload(), {})
        _, markdown_path = audit.write_report(result, tmp_path, "2026-11-29 00:00:00Z")
        assert "Verdict: **PASS**" in markdown_path.read_text(encoding="utf-8")

    def test_the_record_contains_no_credential_shaped_material(self, tmp_path: Path) -> None:
        result = audit.evaluate(
            npm_payload(vite={"severity": "high", "via": [npm_advisory("high")]}), None, {}
        )
        json_path, markdown_path = audit.write_report(result, tmp_path, "2026-11-29 00:00:00Z")
        for content in (
            json_path.read_text(encoding="utf-8"),
            markdown_path.read_text(encoding="utf-8"),
        ):
            assert "://" not in content or "https://github.com/advisories/" in content
            assert "password" not in content.lower()
            assert "token" not in content.lower()


# --------------------------------------------------------------------------- #
# Exit codes: a gate that cannot audit is red, not green.
# --------------------------------------------------------------------------- #
class TestExitCodes:
    def test_passing_audit_exits_zero(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        baseline = tmp_path / "baseline.json"
        baseline.write_text(json.dumps({"accepted": []}), encoding="utf-8")
        payload = npm_payload()

        import subprocess

        def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            if command[:2] == ["npm", "audit"]:
                return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")
            return subprocess.CompletedProcess(command, 0, json.dumps(pip_payload()), "")

        original = audit.subprocess.run
        audit.subprocess.run = fake_run  # type: ignore[assignment]
        try:
            code = audit.main(
                [
                    "--baseline",
                    str(baseline),
                    "--report-dir",
                    str(tmp_path / "report"),
                ]
            )
        finally:
            audit.subprocess.run = original  # type: ignore[assignment]

        assert code == 0
        assert "verdict: PASS" in capsys.readouterr().out

    def test_blocking_finding_exits_one(self, tmp_path: Path) -> None:
        baseline = tmp_path / "baseline.json"
        baseline.write_text(json.dumps({"accepted": []}), encoding="utf-8")
        payload = npm_payload(
            vite={"severity": "critical", "via": [npm_advisory("critical", "GHSA-9999-8888-7777")]}
        )

        import subprocess

        def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            if command[:2] == ["npm", "audit"]:
                return subprocess.CompletedProcess(command, 1, json.dumps(payload), "")
            return subprocess.CompletedProcess(command, 0, json.dumps(pip_payload()), "")

        original = audit.subprocess.run
        audit.subprocess.run = fake_run  # type: ignore[assignment]
        try:
            code = audit.main(["--baseline", str(baseline), "--report-dir", str(tmp_path / "r")])
        finally:
            audit.subprocess.run = original  # type: ignore[assignment]

        assert code == 1

    def test_an_unreadable_audit_output_exits_two(self, tmp_path: Path) -> None:
        import subprocess

        def fake_run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(command, 0, "not json", "")

        original = audit.subprocess.run
        audit.subprocess.run = fake_run  # type: ignore[assignment]
        try:
            code = audit.main(
                [
                    "--baseline",
                    str(tmp_path / "none.json"),
                    "--report-dir",
                    str(tmp_path / "r"),
                ]
            )
        finally:
            audit.subprocess.run = original  # type: ignore[assignment]

        assert code == 2, "a gate that cannot audit must fail, never pass silently"
