"""Only emit explicitly selected metadata. Never log query strings or payloads."""

from collections.abc import Awaitable, Callable
from time import perf_counter
from uuid import uuid4

import structlog
from starlette.requests import Request
from starlette.responses import Response


def configure() -> None:
    """Use one JSON event format for web requests and worker activity."""
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )


async def observe(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Correlate timings and status without collecting raw user data."""
    start = perf_counter()
    request_id = "q_" + uuid4().hex
    request.state.request_id = request_id
    with structlog.contextvars.bound_contextvars(request_id=request_id):
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        structlog.get_logger().info(
            "request",
            method=request.method,
            route=getattr(request.scope.get("route"), "path", "static"),
            status=response.status_code,
            duration_ms=round((perf_counter() - start) * 1000),
        )
        return response
