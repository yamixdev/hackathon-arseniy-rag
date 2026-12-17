from pydantic import BaseModel

from app.presentation.schemas.ask import Source


class SearchResponse(BaseModel):
    items: list[Source]
