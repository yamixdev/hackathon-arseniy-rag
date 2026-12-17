from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": None}},
    )


async def handle_api_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ApiError)
    return error_response(error.status, error.code, str(error))


async def handle_validation(request: Request, error: Exception) -> JSONResponse:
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
