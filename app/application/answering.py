"""Coordinate one question without importing transport or storage libraries."""

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import asdict, replace
from time import perf_counter

from app.application.errors import (
    CacheError,
    IndexNotReady,
    InvalidQuestion,
    LLMConfigError,
    LLMError,
    LLMInvalidResponse,
)
from app.application.models import Answer, AskCommand, Option
from app.application.ports import AnswerCache, Generator, Reranker, Retriever
from app.application.retrieval import PreserveOrder, build_evidence, eligible_passages
from app.application.validation import extract, no_answer, render
from app.domain.access import COMPANIES
from app.domain.evidence import EvidenceSet, Fragment

logger = logging.getLogger(__name__)
type Tokenizer = Callable[[str], list[str]]
FOLLOW_UP = re.compile(
    r"\b(он|она|оно|они|его|ее|их|него|нее|ним|них|ней|этот|этого|этой|эти|этих|там)\b"
)


def mentioned_companies(question: str, terms: Tokenizer) -> set[str]:
    """Recognize complete token sequences, preferring longer company names."""
    text = " " + " ".join(terms(question)) + " "
    mentioned = set()
    for company, name, _ in sorted(COMPANIES, key=lambda row: -len(row[1])):
        phrase = " " + " ".join(terms(name)) + " "
        if phrase in text:
            mentioned.add(company)
            text = text.replace(phrase, " ")
    return mentioned


class AnswerQuestion:
    """Run the same retrieval policy for chat and batch requests."""

    def __init__(
        self,
        retriever: Retriever,
        *,
        tokenize: Tokenizer,
        trace: Callable[[list[Fragment], EvidenceSet], None] | None = None,
        event: Callable[..., None] | None = None,
        generator: Generator | None = None,
        cache: AnswerCache | None = None,
        reranker: Reranker | None = None,
        threshold: float = 0.5,
        top_k: int = 8,
        namespace: str = "",
        require_model: bool = False,
    ) -> None:
        """Bind replaceable answer adapters and the shared evidence selection policy."""
        self.trace = trace
        self.event = event
        self.search = retriever
        self.tokenize = tokenize
        self.generator = generator
        self.cache = cache
        self.reranker = reranker or PreserveOrder()
        self.namespace = namespace
        self.threshold = threshold
        self.top_k = top_k
        self.require_model = require_model
        self.vague = frozenset(tokenize("стоить стоит стоимость цена подскажите помогите узнать"))
        self.comparisons = frozenset(
            tokenize("сравни сравните сравнить сравнение различие отличия")
        )

    async def answer(self, request: AskCommand, *, evaluation: bool = False) -> Answer:
        """Resolve scope, retrieve candidates, and pass only selected evidence onward."""
        question = request.question
        normalized = " ".join(question.split())
        if not normalized:
            raise InvalidQuestion("Введите вопрос.")
        history = self._relevant_history(request, normalized)
        tokens = set(self.tokenize(normalized))
        if not history and tokens <= self.vague:
            return self._clarify()
        mentioned = mentioned_companies(normalized, self.tokenize)
        if request.company and mentioned - {request.company}:
            return no_answer()
        company = request.company or (next(iter(mentioned)) if len(mentioned) == 1 else None)
        scope = request.scope.narrow(company)
        query = " ".join((normalized, *history))
        start = perf_counter()
        hits = await asyncio.to_thread(
            self.search.search, query, company, 50, scope=scope, as_of=request.as_of
        )
        if (
            not hits
            and not (
                await asyncio.to_thread(self.search.stats, scope.corpus_id, as_of=request.as_of)
            )["chunks"]
        ):
            raise IndexNotReady("Загрузите индекс базы знаний или запустите демо.")
        years = set(re.findall(r"\b(?:19|20)[0-9]{2}\b", question))
        passages = eligible_passages(
            question,
            self.reranker.rank(query, hits),
            mentioned,
            years,
            self.threshold,
            historical=request.as_of is not None,
        )
        evidence = build_evidence(
            question, passages, request.top_k or self.top_k, tokenize=self.tokenize
        )
        if self.trace:
            self.trace(hits, evidence)
        if self.event:
            self.event(
                "retrieval",
                candidates=len(hits),
                selected=len(evidence.fragments),
                duration_ms=round((perf_counter() - start) * 1000),
            )
        if not evidence.fragments:
            return no_answer()
        private = {v for hit in passages for v in hit.visibility if v in scope.allowed}
        compare = bool(tokens & self.comparisons) or len(mentioned) > 1 or len(years) > 1
        if not company and len(private) > 1 and not compare:
            return self._clarify(private)
        return await self._generate(request, company, history, evidence, evaluation)

    async def _generate(
        self,
        request: AskCommand,
        company: str | None,
        history: list[str],
        evidence: EvidenceSet,
        evaluation: bool,
    ) -> Answer:
        """Distinguish provider failure from absence of evidence."""
        if self.generator is None:
            if self.require_model:
                return replace(
                    extract(evidence.fragments, "Настройте адрес, модель и ключ провайдера."),
                    generation_error="LLM_CONFIG",
                )
            return extract(evidence.fragments, "В документах найдены следующие фрагменты.")
        key = self._cache_key(request, company, history, evidence)
        cache = None if evaluation else self.cache
        if cache:
            try:
                cached = await asyncio.to_thread(cache.get, key)
                if cached is not None:
                    return cached
            except CacheError:
                self._record("cache_read_failed")
        generation_started = perf_counter()
        try:
            draft = await self.generator.generate(
                request.question, company, history, evidence, evaluation=evaluation
            )
            answer = render(draft, evidence.fragments)
            self._record(
                "generation_finished",
                duration_ms=round((perf_counter() - generation_started) * 1000),
                error=None,
            )
        except LLMError as error:
            self._record(
                "generation_finished",
                duration_ms=round((perf_counter() - generation_started) * 1000),
                error=error.code,
            )
            return self._fallback(error, evidence)
        if cache:
            try:
                await asyncio.to_thread(cache.put, key, answer)
            except CacheError:
                self._record("cache_write_failed")
        return answer

    @staticmethod
    def _fallback(error: LLMError, evidence: EvidenceSet) -> Answer:
        """Map provider failures to a source-backed answer with a stable error code."""
        message = "Модель недоступна. Ниже фрагменты из документов."
        if isinstance(error, LLMConfigError):
            message = "Проверьте адрес модели и LLM_API_KEY."
        elif isinstance(error, LLMInvalidResponse):
            message = (
                "Модель вернула некорректный формат ответа или ссылки. "
                "Ниже фрагменты из документов."
            )

        return replace(extract(evidence.fragments, message), generation_error=error.code)

    def _record(self, event: str, **fields: object) -> None:
        """Emit only selected metadata, including provider timing without payloads."""
        if self.event:
            self.event(event, **fields)
        else:
            logger.info(event)

    def _cache_key(
        self, request: AskCommand, company: str | None, history: list[str], evidence: EvidenceSet
    ) -> str:
        """Include exact question case, access scope, model namespace and selected evidence."""
        question = " ".join(request.question.split())
        identity = (
            self.namespace,
            question,
            company,
            history,
            request.scope.corpus_id,
            sorted(request.scope.allowed),
            request.scope.include_shared,
            str(request.as_of),
            asdict(evidence),
        )
        return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()

    @staticmethod
    def _clarify(choices: set[str] | None = None) -> Answer:
        """Request a subject or company without returning unsupported source references."""
        if choices:
            options = [Option(id=key, label=name) for key, name, _ in COMPANIES if key in choices]
            question = "О какой компании нужно уточнить сведения?"
        else:
            options = []
            question = "Что именно нужно найти? Укажите услугу, модель или номер договора."
        return Answer(
            status="clarification",
            answer_md=question,
            question=question,
            options=options,
        )

    def _relevant_history(self, request: AskCommand, question: str) -> list[str]:
        """Use only the last substantial user question when resolving a follow-up."""
        if not FOLLOW_UP.search(question.casefold().replace("ё", "е")):
            return []
        # Assistant messages may contain unsupported facts, even if the client supplied them.
        for item in reversed(request.history):
            if item.role == "user" and len(self.tokenize(item.content)) >= 3:
                return [" ".join(item.content.split())]
        return []
