"""HTTP projections for health, search and chat."""

from dataclasses import asdict
from datetime import date
from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.application.models import AskCommand, History
from app.application.validation import source
from app.domain.access import SearchScope
from app.presentation.errors import ApiError
from app.presentation.schemas.ask import AskRequest, AskResponse, CompanyId, CorpusId, Source
from app.presentation.schemas.search import SearchResponse

router = APIRouter(prefix="/api")


@router.get("/health")
def health(request: Request, corpus_id: CorpusId = "default") -> dict:
    """Report process, index and provider readiness separately."""
    state = request.app.state
    stats = state.knowledge.stats(corpus_id)
    configured = state.settings.llm_configured
    reachable = state.llm.reachable
    return {
        "status": "ok" if stats["chunks"] and configured and reachable is not False else "degraded",
        "version": request.app.version,
        "process": "alive",
        "index_ready": bool(stats["chunks"]),
        "generation_mode": "model"
        if configured
        else ("extract" if state.settings.llm_mode == "mock" else "configuration_error"),
        "index": stats,
        "llm": {
            "configured": configured,
            "model": state.settings.llm_model,
            "reachable": reachable,
        },
    }


@router.get("/companies")
def companies(request: Request, corpus_id: CorpusId = "default") -> dict:
    """List the configured companies and document counts."""
    return {"companies": request.app.state.knowledge.companies(corpus_id)}


@router.post("/ask", response_model=AskResponse)
async def ask(payload: AskRequest, request: Request) -> AskResponse:
    """Map an HTTP question to the shared answering use case."""
    started = perf_counter()
    answer = await request.app.state.answers.answer(
        AskCommand(
            payload.question,
            payload.company,
            payload.top_k,
            [History(i.role, i.content) for i in payload.history],
            SearchScope(payload.corpus_id),
            payload.as_of,
        )
    )
    return AskResponse(
        **asdict(answer),
        request_id=request.state.request_id,
        latency_ms=round((perf_counter() - started) * 1000),
    )


@router.get("/search", response_model=SearchResponse)
def search(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=2000)],
    corpus_id: CorpusId = "default",
    as_of: date | None = None,
    company: CompanyId | None = None,
    top_k: Annotated[int, Query(ge=1, le=8)] = 8,
) -> SearchResponse:
    """Retrieve ranked candidates within the requested scope and date."""
    if not q.strip():
        raise ApiError(400, "BAD_REQUEST", "Введите запрос для поиска.")
    knowledge = request.app.state.knowledge
    fragments = knowledge.search(q, company, top_k, scope=SearchScope(corpus_id), as_of=as_of)
    if not fragments and not knowledge.stats(corpus_id)["chunks"]:
        raise ApiError(503, "INDEX_NOT_READY", "Загрузите индекс базы знаний или запустите демо.")
    return SearchResponse(
        items=[Source(**asdict(source(number, row))) for number, row in enumerate(fragments, 1)]
    )
