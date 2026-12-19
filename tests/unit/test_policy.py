"""Boundary conditions in access, validity and evidence selection."""

from datetime import date

import pytest

from app.application.ingestion import prepare_batch
from app.domain.access import SearchScope
from app.domain.documents import Period
from app.domain.evidence import focus


def test_invalid_scope_and_empty_period():
    with pytest.raises(ValueError):
        SearchScope("../bad")
    with pytest.raises(ValueError):
        SearchScope(allowed=frozenset({"other"}))
    assert not SearchScope(allowed=frozenset({"mielta"})).narrow("smartagro").allowed
    with pytest.raises(ValueError):
        Period(date(2025, 2, 1), date(2025, 2, 1))


def test_excerpt_limits():
    text = "sensor " + "x" * 4000
    assert focus(text, "sensor") == text[:3600]
    assert focus(text, "a missing") == text[:3600]
    assert focus(text + " command", "command").endswith("command")


def test_batch_failure_never_exports_raw_error():
    reports = []

    def broken(entry):
        raise KeyError("private")

    with pytest.raises(ValueError):
        prepare_batch([], broken, reports.append)
    with pytest.raises(ValueError):
        prepare_batch(
            [{"id": "a", "source_path": "a", "visibility": ["shared"]}], broken, reports.append
        )
    assert reports[0]["documents"][0]["error"] == "KeyError"


def test_failed_batch_may_only_remove_grants():
    from app.domain.access import restrict

    assert restrict(["mielta"], ["shared"]) == ["mielta"]
    assert restrict(["mielta"], ["smartagro"]) == []
    assert restrict(["shared"], ["smartagro"]) == ["smartagro"]


def test_subject_grants_are_distinct_from_search_filters():
    """A trusted subject can narrow permissions but cannot add another corpus."""
    from app.domain.access import AccessGrant
    from app.domain.errors import DomainError

    grant = AccessGrant(
        "employee-1", frozenset({"mielta", "smartagro"}), frozenset({"north"}), include_shared=False
    )
    assert grant.scope("north", "mielta").allowed == frozenset({"mielta"})
    assert not grant.scope("north", "agrodinamika").allowed
    with pytest.raises(DomainError):
        grant.scope("south")
