"""Compose application services and manage resources for one server process."""

import asyncio
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.application.answering import AnswerQuestion
from app.application.catalog import Catalog
from app.application.errors import ApplicationError
from app.application.evaluation import Evaluations
from app.application.jobs import Jobs
from app.application.search import Search
from app.application.services import Services
from app.bootstrap.config import VERSION, Settings
from app.infrastructure.ai.llm import LLMClient
from app.infrastructure.ai.prompts import SYSTEM_PROMPT
from app.infrastructure.cache.answers import SQLiteAnswerCache
from app.infrastructure.jobs.parser import UploadHandler
from app.infrastructure.observability.events import configure, observe
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms
from app.infrastructure.persistence.sqlite.tasks import RunStorage, SQLiteJobs
from app.infrastructure.storage.originals import Originals
from app.presentation.api.documents import router as documents_router
from app.presentation.api.evaluations import router as evaluations_router
from app.presentation.api.routes import router
from app.presentation.errors import ApiError, error_response, handle_api_error, handle_validation


def create_app(
    settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    """Construct an isolated service instance with an optional test transport."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Open resources, recover jobs and join workers before closing the client."""
        database = Database(settings.db_path)
        await asyncio.to_thread(database.initialize)
        async with httpx.AsyncClient(
            timeout=settings.llm_timeout_seconds, transport=transport
        ) as client:
            app.state.settings = settings
            app.state.knowledge = Knowledge(database)
            app.state.documents = Documents(database)
            app.state.catalog = Catalog(app.state.documents, app.state.documents)
            app.state.search = Search(app.state.knowledge)
            originals = Originals(database.path)
            documents = app.state.documents
            app.state.jobs = Jobs(
                SQLiteJobs(database),
                documents,
                originals.put,
                {
                    "upload": UploadHandler(documents, originals),
                    "reindex": lambda job: documents.rebuild_search(),
                },
                structlog.get_logger().info,
            )
            app.state.llm = LLMClient(settings, client)
            app.state.answers = AnswerQuestion(
                app.state.knowledge,
                tokenize=terms,
                event=structlog.get_logger().info,
                generator=app.state.llm if settings.llm_configured else None,
                require_model=settings.llm_mode == "real",
                threshold=settings.abstain_threshold,
                top_k=settings.top_k,
                cache=SQLiteAnswerCache(database),
                namespace=repr((settings.llm_base_url, settings.llm_model, SYSTEM_PROMPT)),
            )
            app.state.evaluations = await asyncio.to_thread(
                Evaluations, app.state.answers, RunStorage(database)
            )

            def health(corpus_id: str) -> dict:
                """Project process configuration and the selected index readiness."""
                stats = app.state.knowledge.stats(corpus_id)
                configured = settings.llm_configured
                reachable = app.state.llm.reachable
                return {
                    "status": "ok"
                    if stats["chunks"] and configured and reachable is not False
                    else "degraded",
                    "version": VERSION,
                    "process": "alive",
                    "index_ready": bool(stats["chunks"]),
                    "generation_mode": "model"
                    if configured
                    else ("extract" if settings.llm_mode == "mock" else "configuration_error"),
                    "index": stats,
                    "llm": {
                        "configured": configured,
                        "model": settings.llm_model,
                        "reachable": reachable,
                    },
                }

            app.state.services = Services(
                app.state.answers,
                app.state.catalog,
                app.state.search,
                app.state.evaluations,
                app.state.jobs,
                health,
                app.state.knowledge.companies,
            )
            pending = await asyncio.to_thread(app.state.jobs.store.pending)
            stopped = asyncio.Event()

            async def supervise() -> None:
                """Reconcile local task checkpoints until the server shuts down."""
                while not stopped.is_set():
                    try:
                        await asyncio.to_thread(app.state.jobs.reconcile)
                    except Exception as error:  # noqa: BLE001 - retry transient storage outages
                        structlog.get_logger().warning(
                            "job_reconciliation_failed", error=type(error).__name__
                        )
                    try:
                        await asyncio.wait_for(stopped.wait(), timeout=1)
                    except TimeoutError:
                        pass

            async with asyncio.TaskGroup() as group:
                group.create_task(asyncio.to_thread(app.state.jobs.recover, pending))
                group.create_task(app.state.evaluations.recover())
                group.create_task(supervise())
                try:
                    yield
                finally:
                    stopped.set()

    app = FastAPI(title="Арсенал RAG", version=VERSION, lifespan=lifespan)
    configure()
    app.middleware("http")(observe)
    app.include_router(router)
    app.include_router(documents_router)
    app.include_router(evaluations_router)
    app.add_exception_handler(ApiError, handle_api_error)
    app.add_exception_handler(RequestValidationError, handle_validation)

    @app.exception_handler(ApplicationError)
    async def application_error(request: Request, error: ApplicationError):
        """Map stable application codes to HTTP status codes."""
        status = {
            "INDEX_NOT_READY": 503,
            "RESOURCE_UNAVAILABLE": 503,
            "BAD_REQUEST": 400,
            "NOT_FOUND": 404,
            "EVALUATION_IN_PROGRESS": 409,
            "REINDEX_IN_PROGRESS": 409,
        }.get(error.code, 500)
        return error_response(status, error.code, str(error))

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, error: HTTPException):
        """Preserve HTTP headers and normalize routing errors."""
        if request.url.path.startswith("/api/"):
            codes = {
                404: ("NOT_FOUND", "Ресурс не найден."),
                405: ("BAD_REQUEST", "Метод не поддерживается."),
            }
            code, message = codes.get(error.status_code, ("BAD_REQUEST", "Запрос отклонён."))
            response = error_response(error.status_code, code, message)
            if error.headers:
                response.headers.update(error.headers)
            return response
        return error_response(error.status_code, "NOT_FOUND", "Страница не найдена.")

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception):
        """Avoid sending exception details to the client."""
        return error_response(500, "INTERNAL", "Внутренняя ошибка сервиса.")

    # Keep unmatched API paths out of the frontend mount.
    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS"],
        include_in_schema=False,
    )
    def unknown_api(path: str):
        """Keep unknown API requests out of the static file mount."""
        raise ApiError(404, "NOT_FOUND", "Ресурс не найден.")

    if (settings.web_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.web_dist, html=True), name="web")
    else:

        @app.get("/", include_in_schema=False)
        def root():
            """Point installations without a web bundle to the API documentation."""
            return RedirectResponse("/docs")

    return app
