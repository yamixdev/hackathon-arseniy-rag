"""Evaluate retrieval, evidence selection and answer references separately."""

import re
from dataclasses import dataclass

from app.application.models import Answer
from app.domain.evidence import EvidenceSet, Fragment


@dataclass(frozen=True)
class Reference:
    """A positive document/page label, or an explicit expected refusal."""

    doc_id: str | None
    pages: tuple[int, ...] = ()

    def matches(self, document: str, page: int | None) -> bool:
        """Accept only labelled documents and their relevant pages."""
        return self.doc_id == document and (not self.pages or page in self.pages)


@dataclass
class Trace:
    """Keep only locations for one offline measurement."""

    candidates: tuple[tuple[str, int | None], ...] = ()
    evidence: tuple[tuple[str, int | None], ...] = ()

    def record(self, hits: list[Fragment], evidence: EvidenceSet) -> None:
        """Observe the actual application pipeline without sending labels to it."""
        self.candidates = tuple((item.doc_id, item.page) for item in hits)
        self.evidence = tuple((item.doc_id, item.page) for item in evidence.fragments)

    def evaluate(self, answer: Answer, label: Reference) -> dict:
        """Report binary hits and the first relevant FTS rank for one question."""
        if label.doc_id is None:
            return {"status": answer.status, "refusal": answer.status == "no_answer"}
        rank = next(
            (i for i, (doc, page) in enumerate(self.candidates, 1) if label.matches(doc, page)),
            None,
        )
        return {
            "status": answer.status,
            "rank": rank,
            "hit_at_8": rank is not None and rank <= 8,
            "evidence_hit": any(label.matches(*item) for item in self.evidence),
            "citation_hit": any(label.matches(item.doc_id, item.page) for item in answer.sources),
        }


def unsupported_numbers(answer: Answer, evidence: EvidenceSet) -> set[str]:
    """Flag literal number and date mismatches offline. This is not semantic verification."""
    pattern = r"(?<!\w)\d+(?:[.,/-]\d+)*(?!\w)"
    body = re.sub(r"\[\d+\]", "", answer.answer_md)
    cited = {s.chunk_id for s in answer.sources}
    sources = " ".join(f.text for f in evidence.fragments if f.chunk_id in cited)
    return set(re.findall(pattern, body)) - set(re.findall(pattern, sources))
