from math import ceil
from typing import Generic, List, TypeVar

from pydantic import BaseModel, Field


T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    size: int = Field(ge=1)
    pages: int = Field(ge=0)


def build_paginated_response(*, items: List[T], total: int, page: int, size: int) -> PaginatedResponse[T]:
    pages = ceil(total / size) if total > 0 else 0
    return PaginatedResponse(items=items, total=total, page=page, size=size, pages=pages)
