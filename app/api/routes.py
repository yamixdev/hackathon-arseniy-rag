from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter, Request

from app.config import VERSION
from app.schemas.ask import AskRequest, AskResponse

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
