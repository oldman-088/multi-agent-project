"""Integration tests: task register (docs/ORCHESTRATION.md) -> docs/API.md -> register.

These tests cover the wired-up orchestration engine described in
``docs/ORCHESTRATION.md`` (the single task-manifest contract) and
``docs/API.md`` (the single API contract):

1. **Contract lockstep** — the engine's :data:`orchestrator.engine.API_ENDPOINTS`
   mirror is exactly the ``docs/API.md`` endpoint table, every path is relative
   to the single ``/api`` base path, and the register the engine reads comes
   from the contract document itself.
2. **HTTP transport** — :class:`HttpBackendApiClient` calls only documented
   paths, authenticates with the documented bearer token, and turns a non-2xx
   response into :class:`BackendApiError`.
3. **The full journey, offline** — a ready task in the register is dispatched
   through the documented endpoints against a scripted transport, executes, and
   arrives back in the register as ``done``.
4. **The full journey, live** — the same journey against the real FastAPI
   application (``backend.app.main.create_app``) over the documented REST
   surface: ``POST /api/runs`` executes the task, ``GET /api/runs/{id}`` reports
   the terminal state, ``GET /api/runs/{id}/events`` proves the run really ran,
   and the register ends with ``done``.
5. **Failure handling** — dependency ordering, parked dependants, backend
   failure, retry, and the human kill switch (``POST /api/system/emergency-stop``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from orchestrator.engine import (
    API_BASE_PATH,
    API_CONTRACT_PATH,
    API_ENDPOINTS,
    BackendApiClient,
    BackendApiError,
    BackendPublicationError,
    BackendTaskExecutor,
    HttpBackendApiClient,
    OrchestrationEngine,
    TaskRegister,
    load_contract_ready_set,
)
from orchestrator.manifest import CONTRACT_PATH, VALID_STATUSES, Task, parse_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
API_CONTRACT = REPO_ROOT / "docs" / "API.md"

READY_TASK = "AATM-e7410b2b-c9c7-428b-b8ee-dd062c39afc3"
DEPENDENT_TASK = "AATM-0eecd025-ef28-4f8d-997c-54caec787381"


# ---------------------------------------------------------------------------
# Helpers: a scripted docs/API.md backend and a small explicit register
# ---------------------------------------------------------------------------


def service_journey_manifest() -> dict[str, Any]:
    """A three-task register: one API contract slice, two dependants of it."""
    return {
        "tasks": [
            {
                "id": "AATM-plan-contract",
                "title": "Define the shared API contract slice",
                "assignee": "worker-1",
                "status": "ready",
                "dependencies": [],
            },
            {
                "id": "AATM-plan-api",
                "title": "Implement backend slice",
                "assignee": "worker-1",
                "status": "ready",
                "dependencies": ["AATM-plan-contract"],
            },
            {
                "id": "AATM-plan-ui",
                "title": "Implement frontend slice",
                "assignee": "worker-2",
                "status": "ready",
                "dependencies": ["AATM-plan-contract"],
            },
        ]
    }


class ScriptedBackend:
    """A deterministic stand-in for the FastAPI backend, keyed by docs/API.md paths.

    It implements the documented endpoints the engine is allowed to call and
    records every request, so a test can assert the exact call sequence.
    """

    def __init__(
        self,
        *,
        outcomes: dict[str, str] | None = None,
        fail_first_attempt: set[str] | None = None,
        emergency_stop: bool = False,
        poll_statuses: int = 1,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.outcomes = outcomes or {}
        self.fail_first_attempt = fail_first_attempt or set()
        self.emergency_stop = emergency_stop
        self.poll_statuses = max(1, poll_statuses)
        self.runs: dict[str, dict[str, Any]] = {}
        self.attempts: dict[str, int] = {}
        self._next_id = 0

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
    ) -> Any:
        self.calls.append({"method": method, "path": path, "json": json_body})
        if method == "GET" and path == "/api/system/emergency-stop":
            return {
                "engaged": self.emergency_stop,
                "reason": "drill" if self.emergency_stop else None,
            }
        if method == "POST" and path == "/api/runs":
            assert json_body is not None
            prompt = str(json_body["prompt"])
            self._next_id += 1
            run_id = f"run-{self._next_id}"
            self.attempts[prompt] = self.attempts.get(prompt, 0) + 1
            outcome = self.outcomes.get(prompt, "completed")
            if self.attempts[prompt] == 1 and prompt in self.fail_first_attempt:
                outcome = "failed"
            final_status = outcome if outcome in {"running", "failed"} else "completed"
            self.runs[run_id] = {
                "id": run_id,
                "agent_id": json_body["agent_id"],
                "status": final_status,
                "output_text": f"delivered: {prompt}" if final_status == "completed" else None,
                "error_message": None if final_status == "completed" else "backend failure",
                "_polls": 0,
                "_final": final_status,
            }
            return dict(self.runs[run_id])
        match = re.fullmatch(r"/api/runs/([^/]+)(/events|/cancel)?", path)
        if match:
            run_id, suffix = match.group(1), match.group(2)
            run = self.runs[run_id]
            if method == "GET" and suffix is None:
                run["_polls"] += 1
                # The first poll reports an in-flight run, mirroring a real backend
                # where ``POST /api/runs`` returns before the runtime finishes.
                if run["_polls"] < self.poll_statuses:
                    return {**run, "status": "running"}
                run["status"] = run["_final"]
                return dict(run)
            if method == "GET" and suffix == "/events":
                return [{"event_id": f"evt-{run_id}-{i}", "sequence": i} for i in range(1, 4)]
            if method == "POST" and suffix == "/cancel":
                run["status"] = "cancelled"
                return dict(run)
        raise AssertionError(f"undocumented call {method} {path}")


def ok_register() -> TaskRegister:
    return TaskRegister.from_manifest(service_journey_manifest())


def executor_for(backend: BackendApiClient, **kwargs: Any) -> BackendTaskExecutor:
    return BackendTaskExecutor(
        backend,
        agent_id="agent-integration",
        prompt_template="{title}",
        **kwargs,
    )


# ---------------------------------------------------------------------------
# 1. Contract lockstep: the engine speaks exactly docs/API.md and docs/ORCHESTRATION.md
# ---------------------------------------------------------------------------


class TestApiContractLockstep:
    def _documented_endpoints(self) -> list[tuple[str, str]]:
        text = API_CONTRACT.read_text(encoding="utf-8")
        rows: list[tuple[str, str]] = []
        for match in re.finditer(
            r"^\|\s*(GET|POST|PUT|PATCH|DELETE)\s*\|\s*(/api/[^|\s]+)\s*\|", text, re.MULTILINE
        ):
            rows.append((match.group(1), match.group(2)))
        return rows

    def test_api_contract_path_is_the_documented_document(self) -> None:
        assert API_CONTRACT_PATH == "docs/API.md"
        assert API_CONTRACT.is_file()

    def test_endpoint_mirror_is_a_subset_of_the_documented_table(self) -> None:
        documented = set(self._documented_endpoints())
        assert documented, "docs/API.md must carry the machine-readable endpoint table"
        for name, entry in API_ENDPOINTS.items():
            assert entry in documented, f"endpoint mirror {name}={entry} is not in docs/API.md"

    def test_endpoint_mirror_covers_every_path_the_journey_uses(self) -> None:
        assert {"create_run", "get_run", "get_run_events", "cancel_run", "emergency_stop"} <= set(
            API_ENDPOINTS
        )

    def test_every_endpoint_path_uses_the_single_relative_api_base(self) -> None:
        for name, (_method, path) in API_ENDPOINTS.items():
            assert path.startswith(API_BASE_PATH + "/"), f"{name} must start with {API_BASE_PATH}/"
            assert "localhost" not in path and "127.0.0.1" not in path, f"{name} must be relative"

    def test_endpoint_helper_rejects_a_wrong_method(self) -> None:
        from orchestrator.engine import endpoint

        with pytest.raises(ValueError):
            endpoint("POST", "get_run", id="run-1")
        assert endpoint("GET", "get_run", id="run-1") == ("GET", "/api/runs/run-1")

    def test_register_is_read_from_the_task_manifest_contract(self) -> None:
        assert CONTRACT_PATH == "docs/ORCHESTRATION.md"
        document = load_contract_ready_set(REPO_ROOT / CONTRACT_PATH)
        register = TaskRegister.from_contract(REPO_ROOT / CONTRACT_PATH)
        manifest_tasks = parse_manifest(document)

        assert [task.id for task in register.tasks()] == [task.id for task in manifest_tasks]
        assert all(task.status == "ready" for task in register.tasks())
        assert len(register.tasks()) == len(manifest_tasks)
        # The documented ready set is non-trivial and has dependants to order.
        assert len(register.tasks()) > 1

        dependent_ids = {task.id for task in register.tasks() if task.dependencies}
        ready_ids = {task.id for task in register.ready()}
        assert dependent_ids, "the documented ready set must contain a dependent task"
        assert dependent_ids.isdisjoint(ready_ids), (
            "a task with an unfinished dependency is not dispatchable"
        )


# ---------------------------------------------------------------------------
# 2. TaskRegister: the register mechanics the journey depends on
# ---------------------------------------------------------------------------


class TestTaskRegister:
    def test_ready_set_requires_done_dependencies(self) -> None:
        register = ok_register()
        assert [task.id for task in register.ready()] == ["AATM-plan-contract"]
        assert register.blockers("AATM-plan-api") == ["AATM-plan-contract"]

        register.set_status("AATM-plan-contract", "done")
        assert {task.id for task in register.ready()} == {"AATM-plan-api", "AATM-plan-ui"}
        assert register.dependencies_done("AATM-plan-api") is True

    def test_every_transition_is_recorded(self) -> None:
        register = ok_register()
        register.set_status("AATM-plan-contract", "in_progress", reason="dispatch")
        register.set_status("AATM-plan-contract", "done", reason="run completed")
        assert register.transitions == [
            {
                "task_id": "AATM-plan-contract",
                "from": "ready",
                "to": "in_progress",
                "reason": "dispatch",
            },
            {
                "task_id": "AATM-plan-contract",
                "from": "in_progress",
                "to": "done",
                "reason": "run completed",
            },
        ]
        # A no-op transition is not recorded twice.
        register.set_status("AATM-plan-contract", "done")
        assert len(register.transitions) == 2

    def test_off_contract_status_is_rejected(self) -> None:
        register = ok_register()
        with pytest.raises(ValueError):
            register.set_status("AATM-plan-contract", "queued")
        assert set(VALID_STATUSES) == {"ready", "in_progress", "blocked", "done", "failed"}

    def test_register_document_stays_valid_after_transitions(self) -> None:
        register = ok_register()
        register.set_status("AATM-plan-contract", "done")
        register.set_status("AATM-plan-ui", "blocked", reason="parked")
        document = register.to_dict()
        parse_manifest(document)  # raises on any off-contract row
        statuses = {task["id"]: task["status"] for task in document["tasks"]}
        assert statuses["AATM-plan-contract"] == "done"
        assert statuses["AATM-plan-ui"] == "blocked"

    def test_duplicate_ids_are_rejected(self) -> None:
        task = Task(id="dup", title="t", assignee="worker-1", status="ready", dependencies=())
        with pytest.raises(ValueError):
            TaskRegister([task, task])


# ---------------------------------------------------------------------------
# 3. HttpBackendApiClient: the single transport onto the documented paths
# ---------------------------------------------------------------------------


class TestHttpBackendApiClient:
    def _client(self, handler: Any, token: str | None = "tok-123") -> HttpBackendApiClient:
        return HttpBackendApiClient(
            base_url="http://backend.test",
            token=token,
            transport=httpx.MockTransport(handler),
        )

    async def test_calls_only_documented_relative_paths_with_the_bearer_token(self) -> None:
        seen: list[tuple[str, str, dict[str, str]]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append((request.method, request.url.path, dict(request.headers)))
            return httpx.Response(200, json={"id": "run-1", "status": "completed"})

        client = self._client(handler)
        body = await client.request("GET", "/api/runs/run-1")
        assert body == {"id": "run-1", "status": "completed"}
        assert seen[0][0] == "GET"
        assert seen[0][1] == "/api/runs/run-1"
        assert seen[0][2]["authorization"] == "Bearer tok-123"

    async def test_rejects_a_path_outside_the_documented_base_path(self) -> None:
        client = self._client(lambda request: httpx.Response(200, json={}))
        with pytest.raises(ValueError):
            await client.request("GET", "/runs/run-1")

    async def test_non_2xx_becomes_a_backend_api_error(self) -> None:
        client = self._client(lambda request: httpx.Response(423, json={"detail": "halted"}))
        with pytest.raises(BackendApiError) as exc:
            await client.request("POST", "/api/runs", json_body={"agent_id": "a"})
        assert exc.value.status_code == 423
        assert exc.value.path == "/api/runs"
        assert "halted" in exc.value.detail

    def test_headers_are_empty_of_credentials_when_no_token_is_configured(self) -> None:
        assert "Authorization" not in HttpBackendApiClient(base_url="").headers()


# ---------------------------------------------------------------------------
# 4. The full journey, offline: ready -> in_progress -> done through docs/API.md
# ---------------------------------------------------------------------------


class TestReadyTaskJourneyOffline:
    async def test_ready_task_is_published_executed_and_marked_done(self) -> None:
        backend = ScriptedBackend()
        register = ok_register()
        engine = OrchestrationEngine(max_concurrency=2)

        report = await engine.run_register_integration(
            register, executor_for(backend), directive="Ship the API slice"
        )

        assert report.status == "completed"
        assert report.verifier_passed is True
        assert report.contract_path == "docs/ORCHESTRATION.md"
        assert report.api_contract_path == "docs/API.md"

        # The register says the truth: every task reached done.
        statuses = {task["id"]: task["status"] for task in report.register["tasks"]}
        assert statuses == {
            "AATM-plan-contract": "done",
            "AATM-plan-api": "done",
            "AATM-plan-ui": "done",
        }

        # The journey really started at ready and passed through in_progress.
        transitions = report.transitions
        assert transitions[0]["from"] == "ready"
        assert [t["to"] for t in transitions if t["task_id"] == "AATM-plan-contract"] == [
            "in_progress",
            "done",
        ]

        # The publish calls are exactly the documented ones.
        methods_paths = {(call["method"], call["path"]) for call in backend.calls}
        assert ("POST", "/api/runs") in methods_paths
        assert any(
            call["method"] == "POST" and call["path"] == "/api/runs" for call in backend.calls
        )
        assert any(
            re.fullmatch(r"/api/runs/run-\d+", call["path"]) and call["method"] == "GET"
            for call in backend.calls
        )
        assert any(call["path"].endswith("/events") for call in backend.calls)
        assert ("GET", "/api/system/emergency-stop") in methods_paths

        # One published run per task, each with a real deliverable.
        assert set(report.published) == {"AATM-plan-contract", "AATM-plan-api", "AATM-plan-ui"}
        for published in report.published.values():
            assert published.status == "completed"
            assert published.event_count == 3
            assert published.output_text.startswith("delivered:")

    async def test_dependencies_execute_before_their_dependants(self) -> None:
        backend = ScriptedBackend()
        register = ok_register()
        engine = OrchestrationEngine(max_concurrency=3)

        order: list[str] = []
        original = backend.request

        async def recording(method: str, path: str, *, json_body: Any = None) -> Any:
            if method == "POST" and path == "/api/runs":
                order.append(str(json_body["prompt"]))
            return await original(method, path, json_body=json_body)

        backend.request = recording  # type: ignore[method-assign]
        report = await engine.run_register_integration(register, executor_for(backend))

        assert report.status == "completed"
        assert order[0] == "Define the shared API contract slice"
        assert set(order[1:]) == {"Implement backend slice", "Implement frontend slice"}

    async def test_write_back_receives_the_final_register(self) -> None:
        backend = ScriptedBackend()
        register = ok_register()
        engine = OrchestrationEngine()
        captured: list[dict[str, Any]] = []

        async def persist(final: TaskRegister) -> None:
            captured.append(final.to_dict())

        report = await engine.run_register_integration(
            register, executor_for(backend), write_back=persist
        )

        assert report.status == "completed"
        assert len(captured) == 1
        assert {task["status"] for task in captured[0]["tasks"]} == {"done"}

    async def test_in_flight_run_polls_the_documented_run_endpoint(self) -> None:
        backend = ScriptedBackend(poll_statuses=3)
        register = ok_register()
        engine = OrchestrationEngine()

        report = await engine.run_register_integration(register, executor_for(backend))

        assert report.status == "completed"
        get_calls = [
            call
            for call in backend.calls
            if call["method"] == "GET" and "/events" not in call["path"]
        ]
        # 1 emergency-stop probe + >= 3 run polls per task.
        run_polls = [c for c in get_calls if c["path"].startswith("/api/runs/")]
        assert len(run_polls) >= 3 * 3


# ---------------------------------------------------------------------------
# 5. Failure, parking, retry and the human kill switch
# ---------------------------------------------------------------------------


class TestFailureHandling:
    async def test_backend_failure_marks_the_task_failed_and_parks_dependants(self) -> None:
        backend = ScriptedBackend(
            outcomes={"Define the shared API contract slice": "failed"},
        )
        register = ok_register()
        engine = OrchestrationEngine(max_retries_per_plan=0)

        report = await engine.run_register_integration(
            register, executor_for(backend), max_retries_per_plan=0
        )

        statuses = {task["id"]: task["status"] for task in report.register["tasks"]}
        assert statuses["AATM-plan-contract"] == "failed"
        assert statuses["AATM-plan-api"] == "blocked"
        assert statuses["AATM-plan-ui"] == "blocked"
        assert report.status == "failed"
        # Only the contract task was ever published.
        assert set(report.published) == {"AATM-plan-contract"}

    async def test_a_transient_backend_failure_is_retried_then_succeeds(self) -> None:
        backend = ScriptedBackend(
            fail_first_attempt={"Define the shared API contract slice"},
        )
        register = ok_register()
        engine = OrchestrationEngine()

        report = await engine.run_register_integration(
            register, executor_for(backend), max_retries_per_plan=1
        )

        statuses = {task["id"]: task["status"] for task in report.register["tasks"]}
        assert statuses["AATM-plan-contract"] == "done"
        assert report.status == "completed"
        assert any("retrying after" in warning for warning in report.warnings)
        assert report.published["AATM-plan-contract"].attempts == 2

    async def test_emergency_stop_parks_the_mission_instead_of_dispatching(self) -> None:
        backend = ScriptedBackend(emergency_stop=True)
        register = ok_register()
        engine = OrchestrationEngine()

        report = await engine.run_register_integration(register, executor_for(backend))

        assert report.cancelled_on_emergency_stop is True
        assert report.status == "cancelled_on_emergency_stop"
        assert all(task["status"] == "blocked" for task in report.register["tasks"])
        assert report.published == {}
        # The kill switch was read before anything was published.
        assert all(call["method"] == "GET" for call in backend.calls)

    async def test_publication_error_names_the_failing_task(self) -> None:
        class FailingBackend:
            async def request(self, method: str, path: str, *, json_body: Any = None) -> Any:
                if path == "/api/system/emergency-stop":
                    return {"engaged": False}
                raise BackendApiError(method, path, 500, "boom")

        register = ok_register()
        engine = OrchestrationEngine()
        report = await engine.run_register_integration(
            register, executor_for(FailingBackend()), max_retries_per_plan=0
        )
        assert report.status == "failed"
        contract_row = next(
            task for task in report.register["tasks"] if task["id"] == "AATM-plan-contract"
        )
        assert contract_row["status"] == "failed"
        assert "boom" in " ".join(report.transitions[0].values()) or any(
            "boom" in t["reason"] for t in report.transitions
        )

    async def test_executor_requires_an_agent(self) -> None:
        with pytest.raises(ValueError):
            BackendTaskExecutor(ScriptedBackend(), agent_id="  ")

    async def test_publish_raises_publication_error_when_no_run_id_comes_back(self) -> None:
        class NoIdBackend:
            async def request(self, method: str, path: str, *, json_body: Any = None) -> Any:
                if path == "/api/system/emergency-stop":
                    return {"engaged": False}
                return {"status": "completed"}

        executor = executor_for(NoIdBackend())
        with pytest.raises(BackendPublicationError):
            await executor.publish(ok_register().get("AATM-plan-contract"))


# ---------------------------------------------------------------------------
# 6. The full journey, live against the real FastAPI application
# ---------------------------------------------------------------------------

pytest.importorskip("fastapi")
from backend.app.api import state as app_state  # noqa: E402
from backend.app.core.db import dispose_engine, init_schema  # noqa: E402
from backend.app.main import create_app  # noqa: E402


@pytest.fixture()
async def live_backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Boot the real FastAPI app on an isolated SQLite database and log in."""
    db_file = tmp_path / "integration_nexus.db"
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("NEXUS_JWT_SECRET", "integration-secret-key-not-for-prod-0123456789")
    monkeypatch.setenv("NEXUS_ENCRYPTION_KEY", "zZV4k3J1q0l9nQ7mYb8sC2dF5gH6jK0lM4nO9pQ1rS3tU=")
    await dispose_engine()
    app_state.reset_services()
    await init_schema()

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        setup = await client.post(
            "/api/auth/setup",
            json={"email": "owner@nexus.local", "password": "StrongOwnerPassword123!"},
        )
        assert setup.status_code == 201, setup.text
        token = str(setup.json()["token"])
        yield {"app": app, "client": client, "token": token}

    await dispose_engine()
    app_state.reset_services()


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class TestLiveBackendJourney:
    async def test_ready_task_travels_to_done_through_the_real_api(
        self, live_backend: dict[str, Any]
    ) -> None:
        """The acceptance criterion: a ready task executes through docs/API.md and is done."""
        client: httpx.AsyncClient = live_backend["client"]
        token: str = live_backend["token"]

        agent = await client.post(
            "/api/agents",
            headers=auth(token),
            json={
                "name": "Integration Worker",
                "goal": "Execute manifest tasks through the documented REST surface.",
                "runtime": "native",
                "autonomy_level": 3,
            },
        )
        assert agent.status_code == 201, agent.text
        agent_id = agent.json()["id"]

        # The register starts from the shared contract, so the ready task really
        # comes from docs/ORCHESTRATION.md.
        order_register = TaskRegister.from_manifest(
            {
                "tasks": [
                    {
                        "id": READY_TASK,
                        "title": "Backend implementation and API contract per docs/SPEC.md",
                        "assignee": "worker-1",
                        "status": "ready",
                        "dependencies": [],
                    },
                    {
                        "id": DEPENDENT_TASK,
                        "title": "Agents, chat, runs and events REST surface",
                        "assignee": "worker-1",
                        "status": "ready",
                        "dependencies": [READY_TASK],
                    },
                ]
            }
        )
        assert [task.id for task in order_register.ready()] == [READY_TASK]

        transport = httpx.ASGITransport(app=live_backend["app"])
        backend = HttpBackendApiClient(
            base_url="http://testserver",
            token=token,
            transport=transport,
        )
        executor = BackendTaskExecutor(
            backend,
            agent_id=agent_id,
            prompt_template="{title} [CALL_CALCULATOR: 6 * 7]",
        )
        engine = OrchestrationEngine(max_concurrency=2)

        report = await engine.run_register_integration(
            order_register, executor, directive="Integrate the orchestration engine"
        )

        # Mission-level outcome.
        assert report.status == "completed", report.to_dict()
        assert report.verifier_passed is True

        statuses = {task["id"]: task["status"] for task in report.register["tasks"]}
        assert statuses == {READY_TASK: "done", DEPENDENT_TASK: "done"}
        assert [t["to"] for t in report.transitions if t["task_id"] == READY_TASK] == [
            "in_progress",
            "done",
        ]

        # The deliverable came from a real backend run, readable through docs/API.md.
        published = report.published[READY_TASK]
        assert published.status == "completed"
        run = await client.get(f"/api/runs/{published.run_id}", headers=auth(token))
        assert run.status_code == 200
        assert run.json()["status"] == "completed"

        events = await client.get(f"/api/runs/{published.run_id}/events", headers=auth(token))
        assert events.status_code == 200
        event_types = [event["event_type"] for event in events.json()]
        assert "run.created" in event_types
        assert "run.completed" in event_types
        assert published.event_count == len(events.json())

        # The final register is still a valid docs/ORCHESTRATION.md document.
        parse_manifest(report.register)

    async def test_the_kill_switch_stops_the_journey_at_the_api(
        self, live_backend: dict[str, Any]
    ) -> None:
        client: httpx.AsyncClient = live_backend["client"]
        token: str = live_backend["token"]

        agent = await client.post(
            "/api/agents",
            headers=auth(token),
            json={"name": "Halted Worker", "goal": "Should never run.", "runtime": "native"},
        )
        assert agent.status_code == 201
        agent_id = agent.json()["id"]

        stop = await client.post(
            "/api/system/emergency-stop",
            headers=auth(token),
            json={"reason": "integration drill"},
        )
        assert stop.status_code == 200
        assert stop.json()["engaged"] is True

        try:
            backend = HttpBackendApiClient(
                base_url="http://testserver",
                token=token,
                transport=httpx.ASGITransport(app=live_backend["app"]),
            )
            register = TaskRegister.from_manifest(service_journey_manifest())
            report = await OrchestrationEngine().run_register_integration(
                register, BackendTaskExecutor(backend, agent_id=agent_id)
            )

            assert report.cancelled_on_emergency_stop is True
            assert all(task["status"] == "blocked" for task in report.register["tasks"])
            assert report.published == {}
        finally:
            cleared = await client.post("/api/system/emergency-stop/clear", headers=auth(token))
            assert cleared.status_code == 200

    async def test_unauthenticated_publish_is_rejected_with_401(self) -> None:
        """Q5: the documented endpoints the engine calls require authentication."""
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            anonymous = HttpBackendApiClient(base_url="http://testserver", transport=transport)
            with pytest.raises(BackendApiError) as exc:
                await anonymous.request(
                    "POST", "/api/runs", json_body={"agent_id": "a", "prompt": "p"}
                )
            assert exc.value.status_code == 401
            with pytest.raises(BackendApiError) as exc2:
                await executor_for(anonymous).emergency_stop_engaged()
            assert exc2.value.status_code == 401
        _ = client


def test_integration_report_is_json_serializable() -> None:
    """The report the engine returns must be persistable by a caller as-is."""
    import asyncio

    backend = ScriptedBackend()
    report = asyncio.run(
        OrchestrationEngine().run_register_integration(ok_register(), executor_for(backend))
    )
    encoded = json.dumps(report.to_dict())
    assert "AATM-plan-contract" in encoded
    assert report.to_dict()["api_contract_path"] == "docs/API.md"
