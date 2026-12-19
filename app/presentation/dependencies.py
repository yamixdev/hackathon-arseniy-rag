"""Resolve the typed application boundary for an HTTP request."""

from typing import cast

from fastapi import Request

from app.application.services import Services


def services(request: Request) -> Services:
    """Return only the public application operations assembled at startup."""
    return cast(Services, request.app.state.services)
