"""Shared pagination & response metadata schemas."""

from __future__ import annotations

from pydantic import BaseModel


class PaginationMeta(BaseModel):
    total: int
    limit: int
    offset: int
    has_more: bool


class ErrorDetailSchema(BaseModel):
    code: str
    message: str
    detail: object | None = None
