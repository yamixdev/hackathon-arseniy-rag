"""Compose application services and manage resources for one server process."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import NoReturn

import httpx
import structlog
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.application.answering import AnswerQuestion
from app.application.catalog import Catalog
from app.application.documents import UploadPolicy
from app.application.evaluation import Evaluations
from app.application.jobs import Jobs
from app.application.search import Search
from app.application.services import Services
from app.bootstrap.config import VERSION, Settings
from app.domain.access import COMPANY_IDS, AccessGrant
from app.infrastructure.ai.llm import LLMClient
from app.infrastructure.ai.prompts import SYSTEM_PROMPT
from app.infrastructure.cache.answers import SQLiteAnswerCache
from app.infrastructure.jobs.parser import UploadHandler
from app.infrastructure.observability.events import configure, observe
from app.infrastructure.parsing.uploads import PARSERS
from app.infrastructure.persistence.sqlite.catalog import Catalog as SQLiteCatalog
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms
from app.infrastructure.persistence.sqlite.tasks import RunStorage, SQLiteJobs
from app.infrastructure.storage.originals import Originals
from app.presentation.api.documents import router as documents_router
from app.presentation.api.evaluations import router as evaluations_router
from app.presentation.api.routes import router
from app.presentation.errors import ApiError, install_errors


def create_app(
    settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    """Construct an isolated service instance with an optional test transport."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        """Open resources, recover jobs and join workers before closing the client."""
        database = Database(settings.db_path)
        await asyncio.to_thread(database.initialize)
        async with httpx.AsyncClient(
            timeout=settings.llm_timeout_seconds, transport=transport
        ) as client:
            app.state.settings = settings
            app.state.knowledge = Knowledge(database)
            app.state.documents = Documents(database)
            app.state.catalog = Catalog(SQLiteCatalog(database), app.state.documents)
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
                policy=UploadPolicy(frozenset(PARSERS.parsers)),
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
                Evaluations, app.state.answers, RunStorage(database), structlog.get_logger().info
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
                AccessGrant("trusted-local", COMPANY_IDS),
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

    install_errors(app)

    # Keep unmatched API paths out of the frontend mount.
    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS"],
        include_in_schema=False,
        response_model=None,
    )
    def unknown_api(path: str) -> NoReturn:
        """Keep unknown API requests out of the static file mount."""
        raise ApiError(404, "NOT_FOUND", "Ресурс не найден.")

    if (settings.web_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.web_dist, html=True), name="web")
    else:

        @app.get("/", include_in_schema=False)
        def root() -> RedirectResponse:
            """Point installations without a web bundle to the API documentation."""
            return RedirectResponse("/docs")

    return app
