"""Request and response shapes."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from foundation.api.text import Text, no_null_bytes
from products.paper_comparison_matrix.domain.evidence import MAX_QUOTE, MAX_VALUE, CellStatus
from products.paper_comparison_matrix.domain.matrices import (
    MAX_TITLE,
    Cell,
    FillStatus,
    NewColumn,
    Origin,
    PaperStatus,
    Row,
)

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), AfterValidator(no_null_bytes)
]
Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE), AfterValidator(no_null_bytes)
]


class FromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MatrixIn(BaseModel):
    name: Name


class ColumnIn(BaseModel):
    name: Name
    instruction: Text = Field(default="", max_length=1_000, description="What to look for in each paper")

    def column(self) -> NewColumn:
        return NewColumn(self.name, self.instruction.strip())


class TitleIn(BaseModel):
    title: Title
    before: Text = Field(max_length=MAX_TITLE, description="The title you saw. Fails if it has changed since")


class Revision(BaseModel):
    revision: int = Field(ge=0, le=2**31 - 1, description="The revision you saw; 0 if the cell was empty")


class CellIn(Revision):
    value: Text = Field(max_length=MAX_VALUE)
    quote: Text = Field(max_length=MAX_QUOTE, description="Passage copied from the paper")


class ApprovalIn(Revision):
    approved: bool


class FillIn(BaseModel):
    method: Literal["rules", "ai"]
    paper_id: UUID | None = Field(default=None, description="Only this paper. Without it, all papers")
    again: bool = Field(default=False, description="Let the AI also replace cells that it filled before")

    @property
    def origin(self) -> Origin:
        return Origin(self.method)


class FillOut(BaseModel):
    papers: int = Field(description="How many papers are being filled")


class MatrixInfoOut(FromAttributes):
    id: UUID
    name: str
    papers: int
    created_by: str
    created_at: datetime


class ColumnOut(FromAttributes):
    id: UUID
    name: str
    instruction: str
    rule: str | None = Field(description="The text rule that can fill this column")


class MatrixOut(MatrixInfoOut):
    columns: list[ColumnOut]


class CellOut(BaseModel):
    value: str
    quote: str
    start: int | None = Field(description="Where the quote is in the text of the paper, in Unicode code points")
    end: int | None
    status: CellStatus
    note: str
    origin: Origin
    revision: int
    edited_by: str | None
    approved_by: str | None

    @classmethod
    def of(cls, cell: Cell) -> CellOut:
        found = cell.finding
        start, end = found.span or (None, None)
        return cls(
            value=found.value, quote=found.quote, start=start, end=end, status=found.status, note=found.note,
            origin=cell.origin, revision=cell.revision, edited_by=cell.edited_by, approved_by=cell.approved_by,
        )


class RowOut(BaseModel):
    id: UUID
    filename: str
    title: str
    status: PaperStatus
    note: str | None = Field(description="Why the paper could not be read, or what was left out")
    fill_status: FillStatus
    fill_note: str | None
    added_by: str
    cells: dict[UUID, CellOut] = Field(description="Cells by the id of their column")

    @classmethod
    def of(cls, row: Row) -> Self:
        return cls(**{**vars(row), "cells": {key: CellOut.of(cell) for key, cell in row.cells.items()}})


class PaperOut(RowOut):
    text: str = Field(description="The file itself is deleted after its text is read")
