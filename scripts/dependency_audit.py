#!/usr/bin/env python3
"""Dependency audit gate for NEXUS AGENT OS (``docs/SPEC.md`` §9, ``AGENTS.md`` E49).

Runs the two real audits of the project's dependency graphs and turns the
result into a pass/fail gate:

* **frontend** — ``npm audit --json`` against ``package-lock.json`` (the lock
  file is what ``npm ci`` installs, so it is what ships).
* **backend** — ``pip-audit`` against the requirement set declared in
  ``pyproject.toml``: ``[project].dependencies``, every
  ``[project.optional-dependencies]`` extra, and ``[build-system].requires``.
  The build requirement is included on purpose: ``setuptools`` is a real
  dependency of an installed distribution and its version is pinned by the
  repository (see ``docs/DEPENDENCY_AUDIT.md`` §5).

The gate **fails** when a *critical* or *high* vulnerability is found and is not
covered by an explicit, dated entry in the baseline
(``tests/ci/dependency-audit-baseline.json``). It also fails when a baseline
entry has expired, so an accepted risk cannot live forever unnoticed.

Severity handling
-----------------
``npm audit`` reports a severity per advisory, and that severity is used
verbatim. ``pip-audit``'s JSON output does not carry a severity at all, so a
Python finding is treated as **blocking by default** (fail closed) instead of
being silently downgraded. That is stricter than "critical or high only" and
never lets an unclassified advisory through.

Every run writes a machine-readable and a human-readable record of the audit
state (``--report-dir``, default ``build/dependency-audit``), which the CI job
uploads as an artifact. Nothing in the report contains a credential, a URL with
userinfo, or an environment dump.

Usage
-----
    python scripts/dependency_audit.py                # full gate
    python scripts/dependency_audit.py --skip-node    # backend only
    python scripts/dependency_audit.py --skip-python  # frontend only
    python scripts/dependency_audit.py --report-dir artifacts/dependency-audit

Exit codes: ``0`` clean, ``1`` blocking vulnerability, ``2`` the gate could not
run (missing tool, unreadable manifest, unparsable audit output). ``2`` is a
failure: a gate that cannot audit must not report green.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Severities that block a merge (``AGENTS.md``; task acceptance criteria).
BLOCKING_SEVERITIES = frozenset({"critical", "high"})

#: Default baseline: an explicit, dated list of accepted findings.
DEFAULT_BASELINE = REPO_ROOT / "tests" / "ci" / "dependency-audit-baseline.json"

#: Default report directory (``build/`` is git-ignored).
DEFAULT_REPORT_DIR = REPO_ROOT / "build" / "dependency-audit"


class GateError(RuntimeError):
    """The gate could not run; this is a failure, never a silent pass."""


@dataclass
class Finding:
    """One vulnerability, normalised across the two ecosystems."""

    ecosystem: str
    package: str
    identifier: str
    severity: str
    title: str = ""
    fix: str = ""
    aliases: tuple[str, ...] = ()
    baselined: bool = False
    reason: str = ""

    @property
    def key(self) -> str:
        return f"{self.ecosystem}:{self.identifier}"

    @property
    def blocking(self) -> bool:
        """A finding blocks unless it is covered by a live baseline entry."""
        if self.baselined:
            return False
        if self.ecosystem == "pip":
            # pip-audit reports no severity: fail closed rather than assume low.
            return True
        return self.severity in BLOCKING_SEVERITIES

    def as_dict(self) -> dict[str, Any]:
        return {
            "ecosystem": self.ecosystem,
            "package": self.package,
            "id": self.identifier,
            "severity": self.severity,
            "title": self.title,
            "fix": self.fix,
            "aliases": list(self.aliases),
            "baselined": self.baselined,
            "baseline_reason": self.reason,
            "blocking": self.blocking,
        }


@dataclass
class AuditResult:
    """Audit state recorded by one gate run."""

    findings: list[Finding] = field(default_factory=list)
    errored: bool = False
    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    baseline_path: str = ""
    commands: list[str] = field(default_factory=list)

    @property
    def blocking(self) -> list[Finding]:
        return [item for item in self.findings if item.blocking]

    @property
    def count(self) -> dict[str, int]:
        counts = {"critical": 0, "high": 0, "moderate": 0, "low": 0, "unknown": 0}
        for item in self.findings:
            counts[item.severity] = counts.get(item.severity, 0) + 1
        return counts

    @property
    def ok(self) -> bool:
        return not self.errored and not self.blocking


# --------------------------------------------------------------------------- #
# Baseline
# --------------------------------------------------------------------------- #
def load_baseline(path: Path | str | None = None) -> dict[str, dict[str, str]]:
    """Load and validate the accepted-findings baseline.

    Shape::

        {"accepted": [{"id": "...", "package": "...", "ecosystem": "npm|pip",
                       "reason": "...", "reviewed": "YYYY-MM-DD",
                       "expires": "YYYY-MM-DD"}]}

    Every entry needs a reason and an expiry: an acceptance without a review
    date is indistinguishable from an oversight.
    """
    target = Path(path) if path is not None else DEFAULT_BASELINE
    if not target.is_file():
        # A missing baseline is not an error: nothing is accepted by default.
        return {}
    raw = json.loads(target.read_text(encoding="utf-8"))
    entries = raw.get("accepted", [])
    if not isinstance(entries, list):
        raise GateError(f"{target}: 'accepted' must be a list")
    accepted: dict[str, dict[str, str]] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise GateError(f"{target}: accepted[{index}] must be an object")
        identifier = str(entry.get("id", "")).strip()
        if not identifier:
            raise GateError(f"{target}: accepted[{index}] is missing 'id'")
        reason = str(entry.get("reason", "")).strip()
        if not reason:
            raise GateError(f"{target}: accepted[{index}] ({identifier}) needs a 'reason'")
        expires = str(entry.get("expires", "")).strip()
        if not _parse_date(expires):
            raise GateError(
                f"{target}: accepted[{index}] ({identifier}) needs 'expires: YYYY-MM-DD'"
            )
        ecosystem = str(entry.get("ecosystem", "")).strip()
        accepted[f"{ecosystem}:{identifier}" if ecosystem else identifier] = {
            "reason": reason,
            "expires": expires,
        }
    return accepted


def _parse_date(value: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def apply_baseline(
    findings: Sequence[Finding],
    baseline: dict[str, dict[str, str]],
    today: dt.date | None = None,
) -> None:
    """Mark findings covered by a *live* baseline entry (mutates in place)."""
    reference = today or dt.date.today()
    for finding in findings:
        entry = baseline.get(finding.key) or baseline.get(finding.identifier)
        if entry is None:
            continue
        expires = _parse_date(entry["expires"])
        if expires is None or expires < reference:
            finding.baselined = False
            finding.reason = f"baseline entry expired on {entry['expires']}"
            continue
        finding.baselined = True
        finding.reason = entry["reason"]


# --------------------------------------------------------------------------- #
# Python requirements from pyproject.toml
# --------------------------------------------------------------------------- #
def extract_python_requirements(pyproject_path: Path | str | None = None) -> list[str]:
    """Return every requirement the backend declares, build requirements included."""
    path = Path(pyproject_path) if pyproject_path is not None else REPO_ROOT / "pyproject.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:  # pragma: no cover - corrupt file
        raise GateError(f"cannot read {path}: {exc}") from exc

    project = data.get("project", {})
    requirements: list[str] = []
    requirements.extend(str(item) for item in project.get("dependencies", []))
    for extra in sorted(project.get("optional-dependencies", {})):
        requirements.extend(str(item) for item in project["optional-dependencies"][extra])
    requirements.extend(str(item) for item in data.get("build-system", {}).get("requires", []))

    # Deduplicate while keeping declaration order (stable, reviewable output).
    seen: set[str] = set()
    unique: list[str] = []
    for requirement in requirements:
        normalised = requirement.strip()
        if normalised and normalised not in seen:
            seen.add(normalised)
            unique.append(normalised)
    if not unique:
        raise GateError(f"{path} declares no requirements to audit")
    return unique


# --------------------------------------------------------------------------- #
# npm audit
# --------------------------------------------------------------------------- #
def parse_npm_audit(payload: dict[str, Any]) -> list[Finding]:
    """Normalise ``npm audit --json`` output into :class:`Finding` records."""
    findings: list[Finding] = []
    vulnerabilities = payload.get("vulnerabilities") or {}
    if not isinstance(vulnerabilities, dict):  # pragma: no cover - registry shape change
        raise GateError("npm audit output has no 'vulnerabilities' object")
    for name, entry in sorted(vulnerabilities.items()):
        if not isinstance(entry, dict):
            continue
        severity = str(entry.get("severity", "unknown"))
        fix = entry.get("fixAvailable")
        if isinstance(fix, dict):
            fix_text = f"{fix.get('name', name)}@{fix.get('version', '?')}"
        elif fix is True:
            fix_text = "npm audit fix"
        else:
            fix_text = "no fix published"
        advisories = [item for item in entry.get("via", []) if isinstance(item, dict)]
        if not advisories:
            # Aggregated package: the severity comes from a dependency, and no
            # single advisory describes it. Record the package itself.
            findings.append(
                Finding(
                    ecosystem="npm",
                    package=name,
                    identifier=f"npm:{name}",
                    severity=severity,
                    title="aggregated from a vulnerable dependency",
                    fix=fix_text,
                )
            )
            continue
        for advisory in advisories:
            url = str(advisory.get("url", ""))
            identifier = url.rstrip("/").rsplit("/", 1)[-1] or f"npm:{name}"
            findings.append(
                Finding(
                    ecosystem="npm",
                    package=name,
                    identifier=identifier,
                    severity=str(advisory.get("severity", severity)),
                    title=str(advisory.get("title", "")),
                    fix=fix_text,
                    aliases=tuple(str(item) for item in advisory.get("cwe", [])),
                )
            )
    return findings


def run_npm_audit(repo_root: Path = REPO_ROOT, timeout: int = 300) -> dict[str, Any]:
    """Run ``npm audit --json`` and return the parsed payload.

    ``npm audit`` exits non-zero whenever it finds anything, so the exit code is
    not the signal: only an unparsable payload is.
    """
    command = ["npm", "audit", "--json"]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            command,
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GateError("npm is not installed, so the frontend audit cannot run") from exc
    except subprocess.TimeoutExpired as exc:  # pragma: no cover - slow network
        raise GateError(f"npm audit timed out after {timeout}s") from exc
    stdout = completed.stdout.strip()
    if not stdout:
        raise GateError(f"npm audit produced no output (exit {completed.returncode})")
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise GateError(f"npm audit did not return JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise GateError("npm audit did not return a JSON object")
    return payload


# --------------------------------------------------------------------------- #
# pip-audit
# --------------------------------------------------------------------------- #
def parse_pip_audit(payload: dict[str, Any]) -> list[Finding]:
    """Normalise ``pip-audit --format json`` output into :class:`Finding` records."""
    findings: list[Finding] = []
    for dependency in payload.get("dependencies", []):
        if not isinstance(dependency, dict):
            continue
        name = str(dependency.get("name", "?"))
        version = str(dependency.get("version", "?"))
        for vuln in dependency.get("vulns", []) or []:
            if not isinstance(vuln, dict):
                continue
            fixes = [str(item) for item in vuln.get("fix_versions", []) or []]
            findings.append(
                Finding(
                    ecosystem="pip",
                    package=name,
                    identifier=str(vuln.get("id", f"{name}@{version}")),
                    # pip-audit carries no severity: fail closed, see module docstring.
                    severity="unknown",
                    title=f"{name} {version}",
                    fix=", ".join(fixes) if fixes else "no fixed release published",
                    aliases=tuple(str(item) for item in vuln.get("aliases", []) or []),
                )
            )
    return findings


def run_pip_audit(
    requirements: Sequence[str],
    python: str = sys.executable,
    timeout: int = 600,
) -> dict[str, Any]:
    """Audit a requirement set with ``pip-audit`` resolved by pip."""
    with tempfile.TemporaryDirectory(prefix="nexus-audit-") as workdir:
        requirements_file = Path(workdir) / "requirements.txt"
        requirements_file.write_text("\n".join(requirements) + "\n", encoding="utf-8")
        command = [
            python,
            "-m",
            "pip_audit",
            "--requirement",
            str(requirements_file),
            "--format",
            "json",
            "--progress-spinner",
            "off",
            "--timeout",
            "60",
        ]
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                command,
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GateError(f"{python} cannot run pip-audit") from exc
        except subprocess.TimeoutExpired as exc:  # pragma: no cover - slow network
            raise GateError(f"pip-audit timed out after {timeout}s") from exc
    stdout = completed.stdout.strip()
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        detail = (completed.stderr or "").strip().splitlines()[-1:] or ["no stderr"]
        raise GateError(
            "pip-audit did not return JSON "
            f"(exit {completed.returncode}, {detail[0] if detail else 'no detail'}). "
            "Install it with: pip install pip-audit"
        ) from exc
    if not isinstance(payload, dict):
        raise GateError("pip-audit did not return a JSON object")
    return payload


# --------------------------------------------------------------------------- #
# Gate
# --------------------------------------------------------------------------- #
def evaluate(
    npm_payload: dict[str, Any] | None,
    pip_payload: dict[str, Any] | None,
    baseline: dict[str, dict[str, str]],
    today: dt.date | None = None,
) -> AuditResult:
    """Combine both audit payloads into a single pass/fail result (pure)."""
    findings: list[Finding] = []
    if npm_payload is not None:
        findings.extend(parse_npm_audit(npm_payload))
    if pip_payload is not None:
        findings.extend(parse_pip_audit(pip_payload))
    apply_baseline(findings, baseline, today=today)
    result = AuditResult(findings=findings)
    if npm_payload is None:
        result.skipped.append("npm")
    if pip_payload is None:
        result.skipped.append("pip")
    return result


def render_markdown(result: AuditResult, generated_at: str) -> str:
    """Human-readable record of the audit state (written next to the JSON)."""
    counts = result.count
    lines = [
        "# Dependency audit — latest run",
        "",
        f"- Generated: `{generated_at}`",
        f"- Baseline: `{result.baseline_path or 'none'}`",
        f"- Verdict: **{'PASS' if result.ok else 'FAIL'}**",
        "- Findings: "
        f"{counts.get('critical', 0)} critical · {counts.get('high', 0)} high · "
        f"{counts.get('moderate', 0)} moderate · {counts.get('low', 0)} low · "
        f"{counts.get('unknown', 0)} unknown",
        "",
        "| Ecosystem | Package | ID | Severity | Blocking | Fix |",
        "|---|---|---|---|---|---|",
    ]
    if not result.findings:
        lines.append("| — | — | — | — | no findings | — |")
    for finding in result.findings:
        blocked = "yes" if finding.blocking else ("baselined" if finding.baselined else "no")
        lines.append(
            f"| {finding.ecosystem} | {finding.package} | {finding.identifier} | "
            f"{finding.severity} | {blocked} | {finding.fix} |"
        )
    if result.skipped:
        lines += ["", f"Skipped ecosystems: {', '.join(result.skipped)}"]
    if result.errors:
        lines += ["", "Errors:"] + [f"- {error}" for error in result.errors]
    return "\n".join(lines) + "\n"


def write_report(result: AuditResult, report_dir: Path, generated_at: str) -> tuple[Path, Path]:
    """Write ``report.json`` + ``report.md`` and return their paths."""
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / "report.json"
    markdown_path = report_dir / "report.md"
    payload = {
        "generated_at": generated_at,
        "baseline": result.baseline_path,
        "ok": result.ok,
        "counts": result.count,
        "skipped": result.skipped,
        "errors": result.errors,
        "commands": result.commands,
        "blocking": [item.as_dict() for item in result.blocking],
        "findings": [item.as_dict() for item in result.findings],
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(result, generated_at), encoding="utf-8")
    return json_path, markdown_path


def _print_summary(result: AuditResult, paths: Iterable[Path]) -> None:
    counts = result.count
    print("── dependency audit ────────────────────────────────────────────")
    for finding in result.findings:
        state = (
            "BLOCKING" if finding.blocking else ("baselined" if finding.baselined else "below gate")
        )
        print(
            f"  [{state}] {finding.ecosystem} · {finding.package} · "
            f"{finding.identifier} · {finding.severity}"
            + (f" — {finding.title}" if finding.title else "")
        )
        if finding.fix:
            print(f"             fix: {finding.fix}")
    print(
        f"  totals: {counts.get('critical', 0)} critical, {counts.get('high', 0)} high, "
        f"{counts.get('moderate', 0)} moderate, {counts.get('low', 0)} low, "
        f"{counts.get('unknown', 0)} unknown"
    )
    for error in result.errors:
        print(f"  error: {error}", file=sys.stderr)
    for path in paths:
        print(f"  report: {path}")
    print(f"  verdict: {'PASS' if result.ok else 'FAIL'}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit the frontend and backend dependencies.")
    parser.add_argument(
        "--baseline", default=str(DEFAULT_BASELINE), help="accepted-findings baseline"
    )
    parser.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR), help="report directory")
    parser.add_argument("--skip-node", action="store_true", help="skip the npm audit")
    parser.add_argument("--skip-python", action="store_true", help="skip the pip-audit run")
    parser.add_argument(
        "--python", default=sys.executable, help="interpreter that provides pip-audit"
    )
    args = parser.parse_args(argv)

    generated_at = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M:%SZ")
    result = AuditResult(baseline_path=args.baseline)

    try:
        baseline = load_baseline(args.baseline)
    except (GateError, json.JSONDecodeError) as exc:
        result.errored = True
        result.errors.append(str(exc))
        baseline = {}

    npm_payload: dict[str, Any] | None = None
    if not args.skip_node and not result.errored:
        try:
            npm_payload = run_npm_audit()
            result.commands.append("npm audit --json")
        except GateError as exc:
            result.errored = True
            result.errors.append(str(exc))

    pip_payload: dict[str, Any] | None = None
    if not args.skip_python and not result.errored:
        try:
            requirements = extract_python_requirements()
            pip_payload = run_pip_audit(requirements, python=args.python)
            result.commands.append(
                f"{args.python} -m pip_audit --requirement <pyproject.toml> --format json"
            )
        except GateError as exc:
            result.errored = True
            result.errors.append(str(exc))

    audited = evaluate(npm_payload, pip_payload, baseline)
    result.findings = audited.findings
    result.skipped = audited.skipped

    paths = write_report(result, Path(args.report_dir), generated_at)
    _print_summary(result, paths)
    return 0 if result.ok else (2 if result.errored else 1)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
