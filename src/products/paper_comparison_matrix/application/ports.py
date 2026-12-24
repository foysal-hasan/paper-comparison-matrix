"""What the matrices need from outside. Each unit of work belongs to one organization."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from foundation.application.ports import JobQueue
from products.paper_comparison_matrix.domain.evidence import Finding
from products.paper_comparison_matrix.domain.matrices import (
    Cell,
    Matrix,
    MatrixInfo,
    NewColumn,
    Origin,
    Paper,
    PaperText,
    Row,
)


@dataclass(frozen=True)
class Upload:
    filename: str
    sha256: str
    content: bytes


@dataclass(frozen=True)
class Usage:
    matrices: int
    papers: int
    reading: int


class MatrixStore(Protocol):
    async def plan(self) -> str: ...
    async def lock(self) -> None:
        """Serialize additions, which are checked against limits."""

    async def usage(self) -> Usage: ...
    async def add_matrix(self, name: str, columns: Sequence[NewColumn], actor: str) -> UUID: ...
    async def matrix(self, matrix_id: UUID) -> Matrix | None: ...
    async def page(self, before: UUID | None, limit: int) -> list[MatrixInfo]: ...
    async def delete_matrix(self, matrix_id: UUID) -> bool: ...
    async def add_column(self, matrix_id: UUID, column: NewColumn) -> None: ...
    async def delete_column(self, matrix_id: UUID, column_id: UUID) -> bool: ...

    async def add_paper(self, matrix_id: UUID, upload: Upload, actor: str) -> UUID | None:
        """Return None when the matrix has a paper with the same content already."""

    async def rows(self, matrix_id: UUID, after: UUID | None, limit: int) -> list[Row]: ...
    async def paper(self, matrix_id: UUID, paper_id: UUID) -> Paper | None: ...
    async def rename_paper(self, matrix_id: UUID, paper_id: UUID, before: str, title: str) -> bool:
        """Only if the title is still `before`."""

    async def delete_paper(self, matrix_id: UUID, paper_id: UUID) -> bool: ...

    async def upload(self, paper_id: UUID) -> Upload | None:
        """The file of a paper that still has to be read."""

    async def finish_reading(self, paper_id: UUID, text: PaperText) -> bool:
        """Also deletes the file. Only while the paper is being read, like the next one."""

    async def fail_reading(self, paper_id: UUID, error: str) -> bool: ...

    async def start_filling(self, matrix_id: UUID, paper_id: UUID | None) -> list[tuple[UUID, int]]:
        """Papers that can be filled and are not being filled, each with its new run number."""

    async def finish_filling(self, paper_id: UUID, run: int, note: str | None) -> bool:
        """Only while this run is the current one, like the next one."""

    async def fail_filling(self, paper_id: UUID, run: int, error: str) -> bool: ...

    async def save_automatic(self, paper_id: UUID, origin: Origin, findings: Mapping[UUID, Finding]) -> None:
        """Skips cells that a person has written or approved in the meantime, and deleted columns."""

    async def save_edit(
        self, paper_id: UUID, column_id: UUID, revision: int, finding: Finding, actor: str
    ) -> Cell | None:
        """Return None if the cell has changed since this revision. Revision 0 is a cell that was empty."""

    async def approve(self, paper_id: UUID, column_id: UUID, revision: int, actor: str | None) -> Cell | None:
        """Without an actor the approval is taken back. None if the cell has changed since this revision."""


class MatrixUnit(Protocol):
    @property
    def store(self) -> MatrixStore: ...
    @property
    def jobs(self) -> JobQueue: ...


class MatrixUnits(Protocol):
    def __call__(self, org_id: UUID) -> AbstractAsyncContextManager[MatrixUnit]: ...
