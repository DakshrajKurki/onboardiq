"""Fix cards: every decision the agent makes is a reviewable, reversible card."""
from __future__ import annotations

import itertools
from typing import Any, Literal

from pydantic import BaseModel, Field

CardKind = Literal["structure", "mapping", "transform", "validation"]
CardStatus = Literal["auto", "pending", "approved", "rejected"]

_ids = itertools.count(1)


class FixCard(BaseModel):
    id: str = Field(default_factory=lambda: f"c{next(_ids)}")
    kind: CardKind
    title: str
    detail: str = ""
    confidence: float | None = None
    status: CardStatus = "pending"
    affected_rows: int | None = None
    before: list[str] = Field(default_factory=list)
    after: list[str] = Field(default_factory=list)
    op: dict[str, Any] | None = None  # machine-readable action, e.g. a transform op

    def approve(self) -> "FixCard":
        self.status = "approved"
        return self

    def reject(self) -> "FixCard":
        self.status = "rejected"
        return self
