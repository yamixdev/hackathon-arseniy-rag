from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app.ai.llm import LLMClient
from app.api.documents import ReindexTask
from app.api.documents import router as documents_router
from app.api.errors import ApiError, error_response, handle_api_error, handle_validation
from app.api.evaluations import router as evaluations_router
from app.api.routes import router
from app.config import VERSION, Settings
from app.db.database import Database
from app.db.documents import Documents
from app.db.knowledge import Knowledge
from app.services.answer_service import AnswerService
from app.services.evaluation import Evaluations


def create_app(
    settings: Settings | None = None, *, transport: httpx.BaseTransport | None = None
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database = Database(settings.db_path)
        database.initialize()
        with httpx.Client(timeout=settings.llm_timeout_seconds, transport=transport) as client:
            app.state.settings = settings
            app.state.knowledge = Knowledge(database)
            app.state.documents = Documents(database)
            app.state.reindex = ReindexTask()
            app.state.llm = LLMClient(settings, client)
            app.state.answers = AnswerService(settings, app.state.knowledge, app.state.llm)
            app.state.evaluations = Evaluations(app.state.answers)
            yield

    app = FastAPI(title="Арсенал RAG", version=VERSION, lifespan=lifespan)
    app.include_router(router)
    app.include_router(documents_router)
    app.include_router(evaluations_router)
    app.add_exception_handler(ApiError, handle_api_error)
    app.add_exception_handler(RequestValidationError, handle_validation)

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, error: HTTPException):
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
        return error_response(500, "INTERNAL", "Внутренняя ошибка сервиса.")

    # Keep unmatched API paths out of the frontend mount.
    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS"],
        include_in_schema=False,
    )
    def unknown_api(path: str):
        raise ApiError(404, "NOT_FOUND", "Ресурс не найден.")

    if (settings.web_dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.web_dist, html=True), name="web")
    else:

        @app.get("/", include_in_schema=False)
        def root():
            return RedirectResponse("/docs")

    return app


app = create_app()
