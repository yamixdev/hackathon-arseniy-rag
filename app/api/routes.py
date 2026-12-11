from time import perf_counter
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Query, Request

from app.api.errors import ApiError
from app.config import VERSION
from app.schemas.ask import AskRequest, AskResponse, CompanyId
from app.schemas.search import SearchResponse
from app.services.answer_service import source

router = APIRouter(prefix="/api")


@router.get("/health")
def health(request: Request) -> dict:
    state = request.app.state
    stats = state.knowledge.stats()
    configured = state.settings.llm_configured
    reachable = state.llm.reachable
    return {
        "status": "ok" if stats["chunks"] and configured and reachable is not False else "degraded",
        "version": VERSION,
        "index": stats,
        "llm": {
            "configured": configured,
            "model": state.settings.llm_model,
            "reachable": reachable,
        },
    }


@router.get("/companies")
def companies(request: Request) -> dict:
    return {"companies": request.app.state.knowledge.companies()}


@router.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest, request: Request) -> AskResponse:
    started = perf_counter()
    answer = request.app.state.answers.answer(payload)
    return AskResponse(
        **answer.model_dump(),
        request_id="q_" + uuid4().hex,
        latency_ms=round((perf_counter() - started) * 1000),
    )


@router.get("/search", response_model=SearchResponse)
def search(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=2000)],
    company: CompanyId | None = None,
    top_k: Annotated[int, Query(ge=1, le=8)] = 8,
) -> SearchResponse:
    if not q.strip():
        raise ApiError(400, "BAD_REQUEST", "Введите запрос для поиска.")
    knowledge = request.app.state.knowledge
    fragments = knowledge.search(q, company, top_k)
    if not fragments and not knowledge.stats()["chunks"]:
        raise ApiError(503, "INDEX_NOT_READY", "Загрузите индекс базы знаний или запустите демо.")
    return SearchResponse(items=[source(number, row) for number, row in enumerate(fragments, 1)])
