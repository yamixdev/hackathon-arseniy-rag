"""Typed operations made available to presentation adapters."""

from collections.abc import Callable
from dataclasses import dataclass

from app.application.answering import AnswerQuestion
from app.application.catalog import Catalog
from app.application.evaluation import Evaluations
from app.application.jobs import Jobs
from app.application.search import Search
from app.domain.access import AccessGrant


@dataclass(frozen=True)
class Services:
    """Expose use cases without exposing database or provider clients."""

    answers: AnswerQuestion
    catalog: Catalog
    search: Search
    evaluations: Evaluations
    jobs: Jobs
    health: Callable[[str], dict]
    companies: Callable[[str], list[dict]]
    access: AccessGrant
