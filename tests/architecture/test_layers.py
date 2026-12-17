"""Exercise the dependency policy on real sources and deliberate counterexamples."""

from graphlib import CycleError

import pytest

from scripts.check_layers import check


def test_direction_and_cycles(tmp_path):
    """Reject reverse dependencies including imports inside a function."""
    domain = tmp_path / "app/domain"
    domain.mkdir(parents=True)
    (domain / "rules.py").write_text("def f():\n    from ..infrastructure import db\n")
    with pytest.raises(AssertionError, match="infrastructure"):
        check(tmp_path)
    (domain / "rules.py").write_text("import app.domain.other")
    (domain / "other.py").write_text("import app.domain.rules")
    with pytest.raises(CycleError):
        check(tmp_path)


def test_application_architecture():
    """Protect import direction on the current checkout."""
    from pathlib import Path

    check(Path(__file__).resolve().parents[2])
