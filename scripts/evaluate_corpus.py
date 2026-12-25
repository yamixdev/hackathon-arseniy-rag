"""Run question-only files through the real application pipeline without answer caching."""

import argparse
import asyncio
import hashlib
import json
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

import httpx

from app.application.answering import AnswerQuestion
from app.application.models import AskCommand
from app.application.retrieval import LexicalReranker
from app.bootstrap.config import Settings
from app.domain.evidence import EvidenceSet, Fragment
from app.infrastructure.ai.llm import LLMClient
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms
from app.presentation.questions import load_questions


class Observation:
    """Record candidates, selected evidence and duration events for one question."""

    def __init__(self) -> None:
        self.candidates: list[Fragment] = []
        self.evidence = EvidenceSet(())
        self.events: list[dict] = []

    def trace(self, hits: list[Fragment], evidence: EvidenceSet) -> None:
        """Capture the same evidence the application passes to its generator."""
        self.candidates = hits
        self.evidence = evidence

    def event(self, name: str, **fields: object) -> None:
        """Keep selected diagnostic events without credentials or provider envelopes."""
        self.events.append({"event": name, **fields})


def location(fragment: Fragment) -> dict:
    """Keep source identity and ranking signals in the compact results file."""
    return {
        key: value
        for key, value in asdict(fragment).items()
        if key in {"doc_id", "chunk_id", "page", "section", "score", "coverage", "revision"}
    }


async def run(database: Path, questions: Path, output: Path, traces: Path) -> None:
    """Evaluate sequentially with current provider settings and explicit output paths."""
    settings = Settings()
    if not settings.llm_configured:
        raise ValueError("A configured real LLM is required")
    items = load_questions(questions.read_bytes(), questions.suffix)
    store = Knowledge(Database(database))
    if not store.stats()["chunks"]:
        raise ValueError("The evaluation database has no current indexed chunks")
    metadata = {
        "started_at": datetime.now(UTC).isoformat(),
        "commit": (
            await asyncio.to_thread(
                subprocess.check_output, ["git", "rev-parse", "HEAD"], text=True
            )
        ).strip(),
        "source_hashes": {
            path.as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path("app").rglob("*.py"))
        },
        "questions_sha256": hashlib.sha256(questions.read_bytes()).hexdigest(),
        "model": settings.llm_model,
        "configured_timeout_seconds": settings.llm_timeout_seconds,
        "evaluation_deadline_seconds": min(settings.llm_timeout_seconds, 25),
        "retries": 0,
        "threshold": settings.abstain_threshold,
        "top_k": settings.top_k,
        "reranker": "LexicalReranker",
        "cache_enabled": False,
        "stats": store.stats(),
        "timing_scope": "application_pipeline_without_http_or_ingestion",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    traces.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as results, traces.open("x", encoding="utf-8") as raw:
        async with httpx.AsyncClient(timeout=settings.llm_timeout_seconds) as client:
            generator = LLMClient(settings, client)
            for item in items:
                observation = Observation()
                runner = AnswerQuestion(
                    store,
                    tokenize=terms,
                    trace=observation.trace,
                    event=observation.event,
                    generator=generator,
                    reranker=LexicalReranker(terms),
                    require_model=True,
                    threshold=settings.abstain_threshold,
                    top_k=settings.top_k,
                )
                start = perf_counter()
                answer = await runner.answer(AskCommand(item.question), evaluation=True)
                record = {
                    "id": item.id,
                    "question": item.question,
                    "duration_ms": round((perf_counter() - start) * 1000, 2),
                    "answer": asdict(answer),
                    "candidates": [location(hit) for hit in observation.candidates],
                    "evidence": [location(hit) for hit in observation.evidence.fragments],
                    "events": observation.events,
                }
                results.write(json.dumps(record, ensure_ascii=False) + "\n")
                results.flush()
                raw.write(
                    json.dumps(
                        {
                            "id": item.id,
                            "candidates": [asdict(hit) for hit in observation.candidates],
                            "evidence": asdict(observation.evidence),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                raw.flush()
                print(item.id, answer.status, answer.generation_error or "-", flush=True)
    metadata["finished_at"] = datetime.now(UTC).isoformat()
    output.with_suffix(".metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main() -> None:
    """Accept only question input, with no gold labels available to generation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", required=True, type=Path)
    parser.add_argument("--questions", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--traces", required=True, type=Path)
    args = parser.parse_args()
    if not args.db_path.is_file():
        parser.error("Database does not exist")
    asyncio.run(run(args.db_path, args.questions, args.output, args.traces))


if __name__ == "__main__":
    main()
