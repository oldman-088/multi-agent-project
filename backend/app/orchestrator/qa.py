"""The QA merge gate: ``run_qa_checks``.

Quality checks decide whether a branch may merge. :func:`run_qa_checks`
executes the project's quality commands, collects one result per check and
reports an overall verdict; :func:`main` turns that verdict into an exit code,
so a failing quality check makes the process exit non-zero — and the CI
``run_qa_checks`` job red — which blocks the merge of the pull request.

Two scopes:

* ``"all"`` — the full project gate, mirroring ``scripts/check.sh``
  (docs/SPEC.md §9): ``ruff check``, ``ruff format --check``, ``mypy`` strict
  and ``pytest`` over every Python slice. This is the scope an AATM worker
  runs programmatically before opening a pull request.
* ``"orchestrator"`` — the same kinds of checks focused on the orchestration
  slice (``backend/app/orchestrator``, the workflow engine in
  ``apps/backend/app/workflows`` and their tests): the fast, task-scoped gate
  wired into CI as the ``run_qa_checks`` job.  The whole-repository gate
  remains the ``check`` job.

The function is dependency-injectable: pass ``checks`` to run an explicit list
of :class:`QACommand` items instead of the defaults (used by the tests, and by
callers that want to gate on their own commands).
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "QACheckReport",
    "QACheckResult",
    "QACommand",
    "default_checks",
    "main",
    "run_qa_checks",
]

#: Repository root (backend/app/orchestrator/qa.py → parents[3]), used as the
#: default working directory so repo-relative check targets always resolve.
REPO_ROOT = Path(__file__).resolve().parents[3]

#: Maximum characters of a check's combined output kept in the report.
OUTPUT_TAIL_LIMIT = 2000

_ALL_LINT_TARGETS: tuple[str, ...] = (
    "orchestrator",
    "backend",
    "integrations",
    "apps/backend",
    "tests",
)
_ALL_MYPY_TARGETS: tuple[str, ...] = ("orchestrator", "backend", "integrations", "apps/backend/app")


def _all_pytest_targets_from_check_script() -> tuple[str, ...]:
    """Read the canonical full-suite pytest arguments from ``scripts/check.sh``.

    The integrated shell check owns the full-suite list. Deriving the QA
    wrapper's targets from its single pytest command prevents these two gates
    from silently diverging as tests are added.
    """
    script_path = REPO_ROOT / "scripts" / "check.sh"
    matches: list[tuple[str, ...]] = []
    for line in script_path.read_text(encoding="utf-8").splitlines():
        if not line.lstrip().startswith("run "):
            continue
        tokens = shlex.split(line)
        if len(tokens) < 4 or tokens[0] != "run":
            continue
        # The check script may spell the module invocation either way; both mean the
        # same command, and `"$PYTHON" -m pytest` is the portable form because it does
        # not depend on the interpreter's console scripts being on PATH.
        # `shlex` does not expand variables, so an interpreter token appears literally
        # as `$PYTHON`; either spelling selects the next token as the module name.
        interpreter = tokens[2]
        is_interpreter = interpreter.startswith("$") or interpreter.endswith("python")
        if interpreter == "pytest":
            target_start = 3
        elif is_interpreter and len(tokens) >= 5 and tokens[3] == "-m" and tokens[4] == "pytest":
            target_start = 5
        elif is_interpreter and len(tokens) >= 4 and tokens[3] == "pytest":
            target_start = 4
        else:
            continue
        targets = tuple(tokens[target_start:])
        if targets and targets[-1] == "-q":
            targets = targets[:-1]
        matches.append(targets)
    if len(matches) != 1 or not matches[0]:
        raise RuntimeError(
            f"expected one full-suite pytest command in {script_path}, found {len(matches)}"
        )
    return matches[0]


_ORCHESTRATOR_LINT_TARGETS: tuple[str, ...] = (
    "backend/app/orchestrator",
    "tests/orchestrator",
    "apps/backend/app",
    "apps/backend/tests",
)
_ORCHESTRATOR_MYPY_TARGETS: tuple[str, ...] = ("backend/app/orchestrator", "apps/backend/app")
_ORCHESTRATOR_PYTEST_TARGETS: tuple[str, ...] = ("tests/orchestrator", "apps/backend/tests")


@dataclass(frozen=True)
class QACommand:
    """One quality check: a stable name and the exact command to run."""

    name: str
    argv: tuple[str, ...]


@dataclass(frozen=True)
class QACheckResult:
    """The outcome of one quality check."""

    name: str
    command: tuple[str, ...]
    passed: bool
    duration_seconds: float
    output_tail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": list(self.command),
            "passed": self.passed,
            "duration_seconds": self.duration_seconds,
            "output_tail": self.output_tail,
        }


@dataclass(frozen=True)
class QACheckReport:
    """The overall verdict of one ``run_qa_checks`` execution."""

    results: tuple[QACheckResult, ...]

    @property
    def passed(self) -> bool:
        """True only when every check passed (and at least one ran)."""
        return bool(self.results) and all(result.passed for result in self.results)

    def failed(self) -> tuple[QACheckResult, ...]:
        """Return the checks that failed, in execution order."""
        return tuple(result for result in self.results if not result.passed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "checks": [result.to_dict() for result in self.results],
        }


def default_checks(scope: str = "all") -> tuple[QACommand, ...]:
    """Return the project's quality checks for ``scope`` (``"all"`` or
    ``"orchestrator"``). Commands run under ``sys.executable -m`` so they use
    the same environment the caller runs in.
    """
    if scope == "all":
        lint_targets = _ALL_LINT_TARGETS
        mypy_targets = _ALL_MYPY_TARGETS
        pytest_targets = _all_pytest_targets_from_check_script()
    elif scope == "orchestrator":
        lint_targets = _ORCHESTRATOR_LINT_TARGETS
        mypy_targets = _ORCHESTRATOR_MYPY_TARGETS
        pytest_targets = _ORCHESTRATOR_PYTEST_TARGETS
    else:
        raise ValueError(f"unknown scope {scope!r}; expected 'all' or 'orchestrator'")
    python = sys.executable
    return (
        QACommand("ruff", (python, "-m", "ruff", "check", *lint_targets)),
        QACommand("format", (python, "-m", "ruff", "format", "--check", *lint_targets)),
        QACommand("mypy", (python, "-m", "mypy", *mypy_targets)),
        QACommand("tests", (python, "-m", "pytest", *pytest_targets, "-q")),
    )


def _default_cwd() -> Path:
    """The repository root when it can be detected, else the current directory."""
    if (REPO_ROOT / "pyproject.toml").is_file():
        return REPO_ROOT
    return Path.cwd()


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _tail(text: str, limit: int = OUTPUT_TAIL_LIMIT) -> str:
    if len(text) <= limit:
        return text
    return text[-limit:]


def run_qa_checks(
    *,
    checks: Sequence[QACommand] | None = None,
    scope: str = "all",
    cwd: Path | None = None,
    timeout_seconds: float = 1800.0,
) -> QACheckReport:
    """Run the quality checks and return the verdict report.

    ``checks`` replaces the default set (``default_checks(scope)``) when given.
    Every check runs sequentially in ``cwd`` (default: the repository root);
    a check passes exactly when its process exits 0. A timeout or a command
    that cannot start counts as a failure — a failing gate must never look
    green. Raises ``ValueError`` when no checks are selected.
    """
    selected = tuple(checks) if checks is not None else default_checks(scope)
    if not selected:
        raise ValueError("run_qa_checks received no checks to run")
    workdir = cwd if cwd is not None else _default_cwd()

    results: list[QACheckResult] = []
    for command in selected:
        started = time.monotonic()
        try:
            completed = subprocess.run(
                list(command.argv),
                cwd=str(workdir),
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_seconds,
            )
            passed = completed.returncode == 0
            output = (completed.stdout or "") + (completed.stderr or "")
        except subprocess.TimeoutExpired as exc:
            passed = False
            output = (
                f"check timed out after {timeout_seconds:g}s\n"
                + _as_text(exc.stdout)
                + _as_text(exc.stderr)
            )
        except OSError as exc:
            passed = False
            output = f"check could not be executed: {exc}"
        results.append(
            QACheckResult(
                name=command.name,
                command=command.argv,
                passed=passed,
                duration_seconds=round(time.monotonic() - started, 3),
                output_tail=_tail(output),
            )
        )
    return QACheckReport(results=tuple(results))


def main(
    argv: Sequence[str] | None = None,
    *,
    checks: Sequence[QACommand] | None = None,
) -> int:
    """CLI entry point: run the gate, print the report, exit 0/1.

    ``checks`` injects an explicit check set (used by the tests); ``argv``
    defaults to ``sys.argv[1:]`` for CLI use, or to no arguments when the
    function is called programmatically with injected checks (a programmatic
    ``main()`` must never parse the host process's argv). Exit codes:
    0 = every check passed, 1 = at least one check failed, 2 = usage error.
    """
    if argv is None and checks is not None:
        argv = []
    parser = argparse.ArgumentParser(
        prog="backend.app.orchestrator.qa",
        description="Run the QA merge gate (run_qa_checks); exits non-zero on failure.",
    )
    parser.add_argument(
        "--scope",
        choices=("all", "orchestrator"),
        default="all",
        help="'all' runs the full project gate (scripts/check.sh); "
        "'orchestrator' runs the task-scoped orchestration gate",
    )
    parser.add_argument(
        "--check",
        action="append",
        dest="selected_names",
        metavar="NAME",
        help="run only the named check(s); repeatable",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list the selected checks and exit without running them",
    )
    parser.add_argument("--json", action="store_true", help="also print the report as JSON")
    args = parser.parse_args(argv)

    selected = tuple(checks) if checks is not None else default_checks(args.scope)
    if args.selected_names:
        available = {command.name for command in selected}
        unknown = [name for name in args.selected_names if name not in available]
        if unknown:
            parser.error(f"unknown check(s) {unknown}; available: {sorted(available)}")
        wanted = set(args.selected_names)
        selected = tuple(command for command in selected if command.name in wanted)
    if not selected:
        parser.error("no checks selected")

    if args.list:
        for command in selected:
            print(f"{command.name}: {' '.join(command.argv)}")
        return 0

    report = run_qa_checks(checks=selected)
    for result in report.results:
        verdict = "PASS" if result.passed else "FAIL"
        print(f"{verdict} {result.name} ({result.duration_seconds:.1f}s)")
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    for failure in report.failed():
        print(f"--- {failure.name} output tail ---")
        print(failure.output_tail)
    print("QA PASSED" if report.passed else "QA FAILED")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
