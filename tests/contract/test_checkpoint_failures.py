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

    async def answer(self, request, *, evaluation):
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
