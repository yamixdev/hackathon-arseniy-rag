"""Public search results."""

from pydantic import BaseModel

from app.presentation.schemas.ask import Source


class SearchResponse(BaseModel):
    """Ordered matching passages for the search endpoint."""

    items: list[Source]
