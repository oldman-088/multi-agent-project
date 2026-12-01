"""Tests for ``backend.app.orchestrator.qa`` — the QA merge gate.

Coverage:
* ``run_qa_checks`` with injected commands: pass/fail verdicts, timeout and
  unexecutable-command failures, output tails, durations, JSON-shaped report;
* ``main`` exit codes — 0 when every check passes, 1 when any fails — plus
  ``--check`` filtering, ``--list`` and unknown-check usage errors;
* the default check sets mirror ``scripts/check.sh`` (``all``) and the
  task-scoped orchestration gate (``orchestrator``).

All executed commands are hermetic (``sys.executable -c`` snippets) — the
suite never needs ruff/mypy/pytest to be installed to decide pass/fail, and
the real gate is exercised by the CI ``run_qa_checks`` job itself.
"""

from __future__ import annotations

import json
import sys

import pytest

from backend.app.orchestrator.qa import (
    QACheckReport,
    QACommand,
    default_checks,
    main,
    run_qa_checks,
)


def ok(name: str) -> QACommand:
    return QACommand(name=name, argv=(sys.executable, "-c", "print('ok')"))


def fail(name: str, code: int = 3) -> QACommand:
    return QACommand(
        name=name,
        argv=(sys.executable, "-c", f"print('boom'); raise SystemExit({code})"),
    )


class TestRunQaChecks:
    def test_all_passing_checks_report_passed(self) -> None:
        report = run_qa_checks(checks=[ok("ruff"), ok("mypy")])
        assert report.passed is True
        assert report.failed() == ()
        assert [result.name for result in report.results] == ["ruff", "mypy"]
        assert all(result.command for result in report.results)
        assert all("ok" in result.output_tail for result in report.results)
        assert all(result.duration_seconds >= 0.0 for result in report.results)

    def test_a_failing_check_fails_the_report(self) -> None:
        report = run_qa_checks(checks=[ok("ruff"), fail("mypy")])
        assert report.passed is False
        failed = report.failed()
        assert [result.name for result in failed] == ["mypy"]
        assert "boom" in failed[0].output_tail

    def test_result_payload_is_json_shaped(self) -> None:
        report = run_qa_checks(checks=[ok("ruff")])
        payload = report.to_dict()
        assert payload["passed"] is True
        assert len(payload["checks"]) == 1
        check = payload["checks"][0]
        assert check["name"] == "ruff"
        assert check["passed"] is True
        assert isinstance(check["command"], list)
        json.dumps(payload)  # must be serializable for the CLI --json output

    def test_nonzero_exit_is_a_failure_whatever_the_code(self) -> None:
        report = run_qa_checks(checks=[fail("tests", code=101)])
        assert report.results[0].passed is False

    def test_timeout_counts_as_a_failure(self) -> None:
        sleeper = QACommand(
            name="slow",
            argv=(sys.executable, "-c", "import time; time.sleep(30)"),
        )
        report = run_qa_checks(checks=[sleeper], timeout_seconds=0.5)
        assert report.passed is False
        assert "timed out" in report.results[0].output_tail

    def test_unexecutable_command_counts_as_a_failure(self) -> None:
        broken = QACommand(name="ghost", argv=("/nonexistent/interpreter", "-c", "pass"))
        report = run_qa_checks(checks=[broken])
        assert report.passed is False
        assert "could not be executed" in report.results[0].output_tail

    def test_no_checks_raises(self) -> None:
        with pytest.raises(ValueError, match="no checks"):
            run_qa_checks(checks=[])

    def test_report_is_immutable(self) -> None:
        report = run_qa_checks(checks=[ok("ruff")])
        assert isinstance(report, QACheckReport)
        with pytest.raises(AttributeError):  # frozen dataclass
            report.passed = True  # type: ignore[misc]

    def test_checks_run_in_the_given_order_and_directory(self, tmp_path) -> None:
        writer = QACommand(
            name="marker",
            argv=(
                sys.executable,
                "-c",
                "from pathlib import Path; Path('seen.txt').write_text('x')",
            ),
        )
        report = run_qa_checks(checks=[writer], cwd=tmp_path)
        assert report.passed is True
        assert (tmp_path / "seen.txt").is_file()


class TestMainExitCodes:
    def test_exit_zero_when_every_check_passes(self, capsys) -> None:
        assert main(checks=[ok("ruff"), ok("mypy")]) == 0
        out = capsys.readouterr().out
        assert "PASS ruff" in out and "PASS mypy" in out
        assert "QA PASSED" in out

    def test_exit_one_when_any_check_fails(self, capsys) -> None:
        assert main(checks=[ok("ruff"), fail("tests")]) == 1
        out = capsys.readouterr().out
        assert "FAIL tests" in out
        assert "QA FAILED" in out
        assert "boom" in out, "the failing check's output tail must be printed"

    def test_check_filter_runs_only_the_named_checks(self, capsys) -> None:
        code = main(["--check", "mypy"], checks=[ok("ruff"), ok("mypy"), ok("tests")])
        assert code == 0
        out = capsys.readouterr().out
        assert "PASS mypy" in out
        assert "PASS ruff" not in out
        assert "PASS tests" not in out

    def test_unknown_check_name_is_a_usage_error(self) -> None:
        with pytest.raises(SystemExit) as excinfo:
            main(["--check", "nope"], checks=[ok("ruff")])
        assert excinfo.value.code == 2

    def test_list_prints_the_commands_without_running_them(self, capsys) -> None:
        code = main(["--list"], checks=[ok("ruff")])
        assert code == 0
        assert "ruff:" in capsys.readouterr().out

    def test_json_flag_prints_the_report(self, capsys) -> None:
        main(["--json"], checks=[ok("ruff")])
        out = capsys.readouterr().out
        payload = json.loads(out[out.index("{") : out.rindex("}") + 1])
        assert payload["passed"] is True

    def test_default_scope_argument_is_accepted(self, capsys) -> None:
        # Injected checks replace the scope's defaults, but the flag must parse.
        assert main(["--scope", "orchestrator"], checks=[ok("ruff")]) == 0
        assert "QA PASSED" in capsys.readouterr().out


class TestDefaultChecks:
    def test_all_scope_mirrors_scripts_check_sh(self) -> None:
        checks = default_checks("all")
        assert [check.name for check in checks] == ["ruff", "format", "mypy", "tests"]
        ruff, fmt, mypy, tests = (check.argv for check in checks)
        assert ruff[1:4] == ("-m", "ruff", "check")
        assert fmt[1:5] == ("-m", "ruff", "format", "--check")
        assert mypy[1:3] == (
            "-m",
            "mypy",
        )
        assert tests[1:3] == (
            "-m",
            "pytest",
        )
        # Same slices and test targets the check script owns.
        assert set(ruff[4:]) == {"orchestrator", "backend", "integrations", "apps/backend", "tests"}
        assert set(mypy[3:]) == {"orchestrator", "backend", "integrations", "apps/backend/app"}
        assert set(tests[3:-1]) == {
            "tests/orchestrator",
            # The workflow engine slice (apps/backend/app/workflows) and its suite.
            "apps/backend/tests",
            "tests/acceptance",
            "tests/test_spec_conformance.py",
            "tests/test_spec_compliance.py",
            "tests/test_deployment_config.py",
            # Executes the documented deployment upgrade/rollback path
            # (upgrade head → downgrade base → upgrade head + downgrade -1)
            # against a throwaway SQLite database (docs/DEPLOYMENT.md §5.5).
            "tests/test_deployment_upgrade_rollback.py",
            "tests/test_browser_bridge_app.py",
            # SPEC §6 Phase 1.3: the userscript ↔ bridge contract suite added with
            # the userscript integration (AATM-7ab57eb7).
            "tests/test_userscript_bundle.py",
            # Tri-locale coverage, RTL correctness and accessibility conformance
            # (docs/SPEC.md §8.2 / §9).
            "tests/test_i18n_accessibility.py",
            # Provider routing and the Claude connections (docs/SPEC.md §4.4 / §13.3).
            "tests/test_provider_routing.py",
            # Alembic upgrade/downgrade cycle on PostgreSQL and the SQLite<->PostgreSQL
            # schema parity (docs/SPEC.md §4.2; skips with a recorded reason when
            # NEXUS_TEST_POSTGRES_URL is absent).
            "tests/test_postgres_parity.py",
            # The comprehensive E2E usage journeys (tests/e2e/) are executed by the
            # CI `e2e` job; this module is the always-run contract gate that keeps
            # their endpoints, hosts and CI wiring honest.
            "tests/test_e2e_journey_contract.py",
            # Production guards: OpenAPI export, production secret barrier and
            # environment-tuned session-cookie Secure flag (AATM-4084c396).
            "tests/test_production_guards.py",
            # OpenAPI contract export and drift check (AATM-c41203d0).
            "tests/test_openapi.py",
            # Production configuration guards (AATM-c41203d0).
            "tests/test_config_guards.py",
        }
        assert tests[-1] == "-q"

    def test_orchestrator_scope_targets_the_deliverable_slice(self) -> None:
        checks = default_checks("orchestrator")
        ruff, fmt, mypy, tests = (check.argv for check in checks)
        targets = {
            "backend/app/orchestrator",
            "tests/orchestrator",
            # The workflow engine slice belongs to the orchestration scope:
            # it is the workforce engine of docs/SPEC.md Phase 3.
            "apps/backend/app",
            "apps/backend/tests",
        }
        assert set(ruff[4:]) == targets
        assert set(fmt[5:]) == targets
        assert set(mypy[3:]) == {"backend/app/orchestrator", "apps/backend/app"}
        assert set(tests[3:-1]) == {"tests/orchestrator", "apps/backend/tests"}

    def test_unknown_scope_raises(self) -> None:
        with pytest.raises(ValueError, match="unknown scope"):
            default_checks("frontend")

    def test_commands_run_under_the_current_interpreter(self) -> None:
        for check in default_checks("all"):
            assert check.argv[0] == sys.executable
            assert check.argv[1] == "-m"


class TestRealGateSmoke:
    """Runs the actual ruff/format gate: the exact commands CI executes.

    Needs the ``[test]`` extra (ruff), which every job that runs pytest
    installs (AGENTS.md E49): the ``check`` job and the ``run_qa_checks`` job
    both `pip install -e ".[test]"` first. Scoped to ruff + format only so the
    suite never re-enters pytest from inside pytest (the full orchestrator
    gate runs in CI as `python -m backend.app.orchestrator.qa --scope orchestrator`).
    """

    def test_orchestrator_scope_lint_gate_is_green_on_the_branch_head(self) -> None:
        code = main(["--scope", "orchestrator", "--check", "ruff", "--check", "format"])
        assert code == 0
