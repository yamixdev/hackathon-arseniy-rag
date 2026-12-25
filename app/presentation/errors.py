"""Translate application failures into the public error envelope."""

from typing import NoReturn

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.application.errors import ApplicationError


class ApiError(Exception):
    """An API-specific failure with a public message."""

    def __init__(self, status: int, code: str, message: str) -> None:
        """Retain the public HTTP status, stable code and user-facing message."""
        super().__init__(message)
        self.status = status
        self.code = code


def error_response(status: int, code: str, message: str) -> JSONResponse:
    """Construct the common error envelope."""
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": None}},
    )


async def handle_api_error(request: Request, error: Exception) -> JSONResponse:
    """Preserve the status and code of a known API error."""
    assert isinstance(error, ApiError)
    return error_response(error.status, error.code, str(error))


async def handle_validation(request: Request, error: Exception) -> JSONResponse:
    """Distinguish malformed JSON from invalid fields."""
    assert isinstance(error, RequestValidationError)
    for issue in error.errors():
        if issue["type"] == "json_invalid":
            return error_response(
                400, "BAD_REQUEST", "Тело запроса должно содержать корректный JSON."
            )
        if issue["loc"] == ("body", "question") and issue["type"] in {
            "string_too_short",
            "string_too_long",
        }:
            return error_response(
                400, "BAD_REQUEST", "Введите вопрос длиной от 1 до 2000 символов."
            )
    return error_response(422, "VALIDATION_ERROR", "Проверьте поля и типы данных запроса.")


def install_errors(app: FastAPI) -> None:
    """Install transport policies without coupling application codes to HTTP."""
    app.add_exception_handler(ApiError, handle_api_error)
    app.add_exception_handler(RequestValidationError, handle_validation)

    @app.exception_handler(ApplicationError)
    async def application_error(request: Request, error: ApplicationError) -> JSONResponse:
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
    async def handle_http_error(request: Request, error: HTTPException) -> JSONResponse:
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
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        """Avoid sending exception details to the client."""
        return error_response(500, "INTERNAL", "Внутренняя ошибка сервиса.")


def reject_unmatched_api(request: Request, routers: tuple[APIRouter, ...]) -> NoReturn:
    """Preserve method errors when the API fallback would otherwise mask a known path."""
    allowed: set[str] = set()
    for route in (route for router in routers for route in router.routes):
        if getattr(route, "path", "") == "/api/{path:path}":
            continue
        pattern = getattr(route, "path_regex", None)
        if pattern is not None and pattern.fullmatch(request.url.path):
            allowed.update(getattr(route, "methods", ()) or ())
    if allowed:
        raise HTTPException(405, headers={"Allow": ", ".join(sorted(allowed))})
    raise ApiError(404, "NOT_FOUND", "Ресурс не найден.")
