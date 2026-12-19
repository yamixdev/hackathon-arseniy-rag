"""Resolve the typed application boundary for an HTTP request."""

from typing import Annotated, cast

from fastapi import Depends, Request

from app.application.services import Services


def services(request: Request) -> Services:
    """Return only the public application operations assembled at startup."""
    return cast(Services, request.app.state.services)


ServicesDependency = Annotated[Services, Depends(services)]
