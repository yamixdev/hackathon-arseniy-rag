import hashlib
import json
import logging
import re
from dataclasses import asdict, replace
from sqlite3 import Error as SQLiteError

from app.ai.llm import Generation, LLMClient, LLMConfigError, LLMError, LLMInvalidResponse
from app.ai.prompts import SYSTEM_PROMPT, build_messages
from app.api.errors import ApiError
from app.config import Settings
from app.db.knowledge import FOLLOW_UP, Fragment, Knowledge, terms
from app.domain.access import COMPANIES
from app.domain.evidence import focus, matches_version
from app.schemas.ask import Answer, AskRequest, Option, Source

logger = logging.getLogger(__name__)
# Keep every adjacent numeric citation, while excluding Markdown links and definitions.
CITATION = re.compile(r"(?<!\\)\[([0-9]+)\](?!(?:\[[0-9]+\])*(?:[:(]|\[(?![0-9]+\])))")
MARKDOWN = re.compile(r"([\\`*_{}\[\]<>])")
MAX_FRAGMENT = 3600
VAGUE_TERMS = frozenset(terms("стоить стоит стоимость цена подскажите помогите узнать"))
COMPARISON_TERMS = frozenset(terms("сравни сравните сравнить сравнение различие отличия"))


def source(number: int, fragment: Fragment) -> Source:
    return Source(
        id=number,
        chunk_id=fragment.chunk_id,
        doc_id=fragment.doc_id,
        doc_title=fragment.doc_title,
        company=fragment.company,
        doc_type=fragment.doc_type,
        page=fragment.page,
        section=fragment.section,
        snippet=excerpt(fragment.text, 300),
        score=fragment.score,
    )


def excerpt(text: str, limit: int) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    prefix = compact[: limit - 1]
    boundary = prefix.rfind(" ")
    return (prefix[:boundary] if boundary >= limit // 2 else prefix) + "…"


def no_answer() -> Answer:
    return Answer(
        status="no_answer",
        answer_md="В предоставленных документах нет информации для ответа. "
        "Попробуйте указать название документа, модель оборудования или номер договора.",
    )


def extract(fragments: list[Fragment], message: str) -> Answer:
    bullets = []
    sources = []
    for number, fragment in enumerate(fragments[:3], 1):
        quote = MARKDOWN.sub(r"\\\1", excerpt(fragment.text, 600))
        bullets.append(f"- «{quote}» [{number}]")
        sources.append(source(number, fragment))
    return Answer(
        status="ok",
        answer_md=message + "\n\n" + "\n".join(bullets),
        confidence="low",
        missing_info=False,
        sources=sources,
    )


def render(generation: Generation, fragments: list[Fragment]) -> Answer:
    if generation.missing:
        return no_answer()
    text = generation.answer.strip()
    markers = CITATION.findall(text)
    allowed = {str(number) for number in range(1, len(fragments) + 1)}
    if not set(markers) <= allowed:
        raise LLMInvalidResponse
    ids = list(dict.fromkeys(int(marker) for marker in markers))
    if not ids or not re.search(r"[^\W\d_]", CITATION.sub("", text)):
        raise LLMInvalidResponse
    if set(ids) != set(generation.used):
        raise LLMInvalidResponse
    indices = {number: position for position, number in enumerate(ids, 1)}
    return Answer(
        status="ok",
        answer_md=CITATION.sub(lambda match: f"[{indices[int(match[1])]}]", text),
        confidence=generation.confidence,
        missing_info=False,
        sources=[source(indices[number], fragments[number - 1]) for number in ids],
    )


def mentioned_companies(question: str) -> set[str]:
    text = " " + " ".join(terms(question)) + " "
    mentioned = set()
    for company, name, _ in sorted(COMPANIES, key=lambda row: -len(row[1])):
        phrase = " " + " ".join(terms(name)) + " "
        if phrase in text:
            mentioned.add(company)
            text = text.replace(phrase, " ")
    return mentioned


class AnswerService:
    def __init__(self, settings: Settings, knowledge: Knowledge, llm: LLMClient) -> None:
        self.settings = settings
        self.knowledge = knowledge
        self.llm = llm

    def answer(self, request: AskRequest, *, evaluation: bool = False) -> Answer:
        question = request.question
        normalized = " ".join(question.split())
        if not normalized:
            raise ApiError(400, "BAD_REQUEST", "Введите вопрос.")
        history = self._relevant_history(request, normalized)
        question_terms = set(terms(normalized))
        if not history and question_terms <= VAGUE_TERMS:
            return self._clarify()

        mentioned = mentioned_companies(normalized)
        if request.company and mentioned - {request.company}:
            return no_answer()
        company = request.company
        if company is None and len(mentioned) == 1:
            company = next(iter(mentioned))

        query = " ".join((normalized, *history))
        fragments = self.knowledge.search(query, company, request.top_k or self.settings.top_k)
        if not fragments and not self.knowledge.stats()["chunks"]:
            raise ApiError(
                503, "INDEX_NOT_READY", "Загрузите индекс базы знаний или запустите демо."
            )
        if len(mentioned) > 1:
            fragments = [
                fragment
                for fragment in fragments
                if set(fragment.visibility).intersection(mentioned | {"shared"})
            ]

        years = set(re.findall(r"\b(?:19|20)[0-9]{2}\b", question))
        if years:
            fragments = [
                fragment
                for fragment in fragments
                if years.intersection(
                    terms(f"{fragment.doc_title} {fragment.section or ''} {fragment.text}")
                )
            ]
        relevant = [
            replace(fragment, text=focus(fragment.text, question))
            for fragment in fragments
            if fragment.coverage >= self.settings.abstain_threshold
            and matches_version(
                question, f"{fragment.doc_title} {fragment.section or ''} {fragment.text}"
            )
        ]
        if not relevant:
            return no_answer()

        private = {name for fragment in relevant for name in fragment.visibility} - {"shared"}
        if company:
            private.intersection_update({company})
        cross_company = (
            bool(COMPARISON_TERMS & question_terms) or len(mentioned) > 1 or len(years) > 1
        )
        if company is None and len(private) > 1 and not cross_company:
            return self._clarify(private)

        if not self.settings.llm_configured:
            if self.settings.llm_mode == "real":
                return extract(relevant, "Настройте адрес, модель и ключ провайдера.").model_copy(
                    update={"generation_error": "LLM_CONFIG"}
                )
            return extract(relevant, "В документах найдены следующие фрагменты.")

        key = None if evaluation else self._cache_key(normalized, company, history, relevant)
        cached = self.knowledge.get_cached(key) if key else None
        if cached is not None:
            return Answer.model_validate_json(cached)
        try:
            messages = build_messages(
                question,
                company,
                history,
                [
                    {
                        "id": number,
                        "document": fragment.doc_title,
                        "company": fragment.company,
                        "section": fragment.section,
                        "page": fragment.page,
                        "text": excerpt(fragment.text, MAX_FRAGMENT),
                    }
                    for number, fragment in enumerate(relevant, 1)
                ],
            )
            answer = render(self.llm.generate(messages, evaluation=evaluation), relevant)
        except LLMError as error:
            logger.warning("LLM fallback (%s)", type(error).__name__)
            message = "Модель недоступна. Ниже фрагменты из документов."
            if isinstance(error, LLMConfigError):
                message = "Проверьте адрес модели и LLM_API_KEY."
            elif isinstance(error, LLMInvalidResponse):
                message = (
                    "Модель вернула некорректный формат ответа или ссылки. "
                    "Ниже фрагменты из документов."
                )
            return extract(relevant, message).model_copy(update={"generation_error": error.code})
        try:
            if key:
                self.knowledge.cache(key, answer.model_dump_json())
        except SQLiteError:
            logger.warning("Could not save an answer to the cache")
        return answer

    @staticmethod
    def _clarify(choices: set[str] | None = None) -> Answer:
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

    @staticmethod
    def _relevant_history(request: AskRequest, question: str) -> list[str]:
        if not FOLLOW_UP.search(question.casefold().replace("ё", "е")):
            return []
        # Assistant messages may contain unsupported facts, even if the client supplied them.
        for item in reversed(request.history):
            if item.role == "user" and len(terms(item.content)) >= 3:
                return [" ".join(item.content.split())]
        return []

    def _cache_key(
        self, question: str, company: str | None, history: list[str], fragments: list[Fragment]
    ) -> str:
        data = (
            SYSTEM_PROMPT,
            question if re.search("[a-zA-Z]", question) else question.casefold(),
            company,
            history,
            self.settings.llm_base_url,
            self.settings.llm_model,
            [asdict(fragment) for fragment in fragments],
        )
        return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode("utf-8")).hexdigest()
