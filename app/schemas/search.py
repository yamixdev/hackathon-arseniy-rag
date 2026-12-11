from pydantic import BaseModel

from app.schemas.ask import Source


class SearchResponse(BaseModel):
    items: list[Source]
