"""Durable checkpoint contracts under interrupted storage writes."""

import asyncio

import pytest

from app.application.evaluation import EvaluationQuestion, Evaluations, RunBusy
from app.application.models import Answer
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.tasks import RunStorage

QUESTIONS = (EvaluationQuestion(1, "sensor"),)


class Offline:
    """Answer without a network or document corpus."""

    async def answer(self, request, *, evaluation=False):
        return Answer("ok", "sensor")


@pytest.fixture
def database(tmp_path):
    db = Database(tmp_path / "checkpoints.db")
    db.initialize()
    return db


def test_terminal_write_failure_keeps_slot_until_durable(database, monkeypatch):
    """A missing commit cannot expose a result or let another run overtake it."""
    store = RunStorage(database)
    save = store.save

    def unavailable(run):
        if run.state == "completed":
            raise OSError("checkpoint")
        save(run)

    monkeypatch.setattr(store, "save", unavailable)
    service = Evaluations(Offline(), store)
    first = service.start(QUESTIONS)["id"]
    with pytest.raises(OSError):
        asyncio.run(service.run(first))
    assert service.status(first)["status"] == "running"
    with pytest.raises(RunBusy):
        service.start(QUESTIONS)
    restored = Evaluations(Offline(), RunStorage(database))
    asyncio.run(restored.recover())
    assert restored.status(first)["status"] == "completed"
    assert restored.start(QUESTIONS)["id"] != first


def test_resume_all_legacy_runs():
    """Earlier databases could contain several active runs in insertion order."""
    from app.application.evaluation import EvaluationRun

    class Legacy:
        def load(self):
            return [EvaluationRun(name, QUESTIONS) for name in ("a", "b")]

        def save(self, run):
            pass

    service = Evaluations(Offline(), Legacy())
    asyncio.run(service.recover())
    assert [service.status(i)["status"] for i in ("a", "b")] == ["completed", "completed"]


def test_concurrent_services_cannot_both_accept(database):
    """SQLite rejects a second admission from a service with stale in-memory state."""
    first, second = (Evaluations(Offline(), RunStorage(database)) for _ in range(2))
    first.start(QUESTIONS)
    with pytest.raises(RunBusy):
        second.start(QUESTIONS)


def test_partial_checkpoint_failure_reports_last_persisted_prefix(database, monkeypatch):
    """No uncommitted row counts as completed after an interrupted batch."""
    store = RunStorage(database)
    save = store.save

    def unavailable(run):
        if run.state == "running" and len(run.rows) == 2:
            raise OSError("checkpoint")
        save(run)

    monkeypatch.setattr(store, "save", unavailable)
    service = Evaluations(Offline(), store)
    first = service.start((*QUESTIONS, EvaluationQuestion(2, "another")))["id"]
    asyncio.run(service.run(first))
    restored = Evaluations(Offline(), RunStorage(database))
    assert service.status(first) == restored.status(first)
    assert restored.status(first)["processed"] == 1
    assert restored.status(first)["status"] == "failed"


def test_rebuild_checkpoint_reconciles_without_replaying_work(database, monkeypatch):
    """Retry a transient outage and reconcile a longer one once writes return."""
    from app.application.jobs import Jobs
    from app.infrastructure.persistence.sqlite.documents import Documents
    from app.infrastructure.persistence.sqlite.tasks import SQLiteJobs

    store = SQLiteJobs(database)
    finish = store.finish
    rebuilt = []
    service = Jobs(
        store,
        Documents(database),
        lambda raw: "",
        {"reindex": lambda job: rebuilt.append(job.id)},
        lambda *a, **kw: None,
    )
    job = service.reindex()["task_id"]

    def outage(*args):
        raise OSError("checkpoint")

    with monkeypatch.context() as m:
        m.setattr(store, "finish", outage)
        with pytest.raises(OSError):
            service.run(job)
    assert service.get(job)["status"] == "completed"
    next_job = service.reindex()["task_id"]
    failures = [True]

    def transient(*args):
        if failures:
            failures.pop()
            raise OSError("checkpoint")
        finish(*args)

    monkeypatch.setattr(store, "finish", transient)
    service.run(next_job)
    assert service.get(next_job)["status"] == "completed"
    assert rebuilt == [job, next_job]


def test_expired_claim_is_recovered_without_server_restart(database):
    """Replace lost owners without reclaiming a handler that is still running."""
    from app.application.jobs import Jobs
    from app.infrastructure.persistence.sqlite.documents import Documents
    from app.infrastructure.persistence.sqlite.tasks import SQLiteJobs

    store = SQLiteJobs(database)
    rebuilt = []

    def handler(job):
        rebuilt.append(job.id)
        service.reconcile(expiry_seconds=0)

    service = Jobs(
        store, Documents(database), lambda raw: "", {"reindex": handler}, lambda *a, **kw: None
    )
    job = service.reindex()["task_id"]
    assert store.claim(job)
    service.reconcile(expiry_seconds=0)
    assert service.get(job)["status"] == "completed"
    assert rebuilt == [job]


def test_evaluation_has_durable_attempt_and_terminal_metadata(database):
    """Restarted work retains the same lifecycle counters and timestamps."""
    store = RunStorage(database)
    service = Evaluations(Offline(), store)
    run_id = service.start(QUESTIONS)["id"]
    asyncio.run(service.run(run_id))
    run = next(run for run in store.load() if run.id == run_id)
    assert run.attempts == 1
    assert run.created_at
    assert run.finished_at is not None
    assert run.job_state.value == "succeeded"


def test_storage_unavailability_has_an_application_error(tmp_path):
    """Callers handle a stable failure without importing the SQL driver."""
    from app.application.errors import InfrastructureError
    from app.infrastructure.persistence.sqlite.knowledge import Knowledge

    missing = Database(tmp_path / "absent" / "index.db")
    with pytest.raises(InfrastructureError):
        Knowledge(missing).stats()


def test_cancelled_evaluation_remains_terminal_when_an_answer_is_in_flight(database):
    """Late provider results cannot overwrite an accepted cancellation."""

    class Slow:
        async def answer(self, request, *, evaluation=False):
            service.cancel(run_id)
            return Answer("ok", "late")

    store = RunStorage(database)
    service = Evaluations(Slow(), store)
    run_id = service.start(QUESTIONS)["id"]
    asyncio.run(service.run(run_id))
    run = next(run for run in store.load() if run.id == run_id)
    assert run.job_state.value == "cancelled"
    assert not run.rows
    assert service.start(QUESTIONS)["id"] != run_id


def test_cancelled_rebuild_cannot_be_claimed_again(database):
    """A pending cancellation has a durable terminal state."""
    from app.application.jobs import Jobs
    from app.infrastructure.persistence.sqlite.documents import Documents
    from app.infrastructure.persistence.sqlite.tasks import SQLiteJobs

    executed = []
    service = Jobs(
        SQLiteJobs(database),
        Documents(database),
        lambda raw: "",
        {"reindex": lambda job: executed.append(job.id)},
        lambda *a, **kw: None,
    )
    identifier = service.reindex()["task_id"]
    assert service.cancel(identifier)
    service.run(identifier)
    assert not executed
    assert service.get(identifier)["status"] == "error"


def test_rejected_storage_write_has_a_stable_adapter_error(database):
    """SQL constraint failures preserve their cause without leaking a driver contract."""
    from app.application.errors import InfrastructureError

    with database.connect() as connection:
        connection.execute("CREATE TABLE unique_values(value TEXT UNIQUE)")
        connection.execute("INSERT INTO unique_values VALUES ('one')")
    with pytest.raises(InfrastructureError):
        with database.connect() as connection:
            connection.execute("INSERT INTO unique_values VALUES ('one')")
