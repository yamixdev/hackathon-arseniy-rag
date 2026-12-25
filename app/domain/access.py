"""Organizational visibility and search permissions."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from app.domain.documents import corpus
from app.domain.errors import DomainError

type CompanyId = Literal["mielta", "smartagro", "agrodinamika"]
type VisibilityId = CompanyId | Literal["shared"]

COMPANIES = (
    ("mielta", "Миэлта", "parent"),
    ("smartagro", "СмартАгро", "subsidiary"),
    ("agrodinamika", "Агродинамика", "subsidiary"),
)
COMPANY_IDS = frozenset(company for company, _, _ in COMPANIES)


def visibility(values: Iterable[str]) -> list[str]:
    """Normalize once for every input channel, rejecting ambiguous assignments."""
    allowed = sorted(set(values))
    if not allowed or not set(allowed) <= COMPANY_IDS | {"shared"}:
        raise DomainError("Missing or unknown company")
    if "shared" in allowed and len(allowed) != 1:
        raise DomainError("Use shared by itself")
    return allowed


def parse_visibility(value: str) -> list[str]:
    """Read comma-separated visibility from a form or command."""
    return visibility(item.strip() for item in value.split(","))


@dataclass(frozen=True, slots=True)
class SearchScope:
    """Trusted local access to one corpus, narrowed by a company filter."""

    corpus_id: str = "default"
    allowed: frozenset[str] = COMPANY_IDS
    include_shared: bool = True

    def __post_init__(self) -> None:
        """Validate the corpus and company set before search permissions can be narrowed."""
        corpus(self.corpus_id)
        if not self.allowed <= COMPANY_IDS:
            raise DomainError("Unknown company")

    def narrow(self, company: str | None) -> "SearchScope":
        """A filter can only remove permissions."""
        allowed = self.allowed if company is None else self.allowed.intersection({company})
        return SearchScope(self.corpus_id, allowed, self.include_shared)


def restrict(previous: list[str], reviewed: list[str]) -> list[str]:
    """Apply revocations immediately and postpone grants until publication."""
    requested = visibility(reviewed)
    if "shared" in previous:
        return requested
    if "shared" in requested:
        return previous
    return sorted(set(previous).intersection(requested))


@dataclass(frozen=True)
class AccessGrant:
    """Trusted subject permissions independent of client-selected search filters."""

    subject_id: str
    companies: frozenset[str]
    corpora: frozenset[str] | None = None
    include_shared: bool = True

    def __post_init__(self) -> None:
        """Reject blank subjects and unknown company grants at the domain boundary."""
        if not self.subject_id.strip() or not self.companies <= COMPANY_IDS:
            raise DomainError("Invalid subject permissions")

    def scope(self, corpus_id: str, company: str | None = None) -> SearchScope:
        """Reject inaccessible corpora and apply only narrowing company filters."""
        if self.corpora is not None and corpus_id not in self.corpora:
            raise DomainError("Corpus is outside subject permissions")
        return SearchScope(corpus_id, self.companies, self.include_shared).narrow(company)
