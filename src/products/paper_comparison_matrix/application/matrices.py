"""Matrices, their papers and columns, cells that people edit and approve, and exports."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Sequence
from uuid import UUID

from foundation.domain.errors import Conflict, InvalidInput, LimitReached, NotFound, TooManyRequests
from foundation.domain.plans import PLANS
from foundation.domain.quotes import Source
from products.paper_comparison_matrix.domain import export
from products.paper_comparison_matrix.domain.evidence import assess
from products.paper_comparison_matrix.domain.export import ExportKind
from products.paper_comparison_matrix.domain.matrices import (
    DEFAULT_COLUMNS,
    MAX_COLUMNS,
    MAX_PAPERS,
    Cell,
    Matrix,
    MatrixInfo,
    NewColumn,
    Paper,
    PaperStatus,
    Row,
    is_pdf,
)

from .filling import NO_MATRIX, READ_JOB
from .ports import MatrixStore, MatrixUnits, Upload

NO_PAPER = "There is no such paper in this matrix."
CELL_CHANGED = "This cell has changed since you opened it. Open it again to see the new version."
MAX_READING = 50
TEXT_FILES = (".txt", ".md")
EXPORT_PAGE = 25


class Matrices:
    def __init__(self, units: MatrixUnits):
        self._units = units

    async def add(self, org_id: UUID, name: str, actor: str) -> Matrix:
        async with self._units(org_id) as unit:
            await unit.store.lock()
            limit = PLANS[await unit.store.plan()].storage_items
            if (await unit.store.usage()).matrices >= limit:
                raise LimitReached(f"Your plan keeps {limit:,} matrices. Delete one or upgrade.")
            return await _matrix(unit.store, await unit.store.add_matrix(name, DEFAULT_COLUMNS, actor))

    async def get(self, org_id: UUID, matrix_id: UUID) -> Matrix:
        async with self._units(org_id) as unit:
            return await _matrix(unit.store, matrix_id)

    async def page(self, org_id: UUID, before: UUID | None, limit: int) -> list[MatrixInfo]:
        async with self._units(org_id) as unit:
            return await unit.store.page(before, limit)

    async def delete(self, org_id: UUID, matrix_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_matrix(matrix_id):
                raise NotFound(NO_MATRIX)

    async def add_column(self, org_id: UUID, matrix_id: UUID, column: NewColumn) -> Matrix:
        async with self._units(org_id) as unit:
            await unit.store.lock()
            if len((await _matrix(unit.store, matrix_id)).columns) >= MAX_COLUMNS:
                raise InvalidInput(f"A matrix can have {MAX_COLUMNS} columns.")
            await unit.store.add_column(matrix_id, column)
            return await _matrix(unit.store, matrix_id)

    async def delete_column(self, org_id: UUID, matrix_id: UUID, column_id: UUID) -> Matrix:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_column(matrix_id, column_id):
                raise NotFound("There is no such column in this matrix.")
            return await _matrix(unit.store, matrix_id)

    # Papers

    async def add_paper(self, org_id: UUID, matrix_id: UUID, filename: str, content: bytes, actor: str) -> Paper:
        """The file is read in the background and deleted afterwards. Its text is kept."""
        filename = _clean_name(filename)
        if not content.strip():
            raise InvalidInput(f"{filename} is empty.")
        if not is_pdf(content) and not filename.lower().endswith(TEXT_FILES):
            raise InvalidInput(f"{filename} is not a PDF, .txt or .md file.")
        upload = Upload(filename, hashlib.sha256(content).hexdigest(), content)
        async with self._units(org_id) as unit:
            await unit.store.lock()
            matrix, usage = await _matrix(unit.store, matrix_id), await unit.store.usage()
            limit = PLANS[await unit.store.plan()].storage_items
            if usage.papers >= limit:
                raise LimitReached(f"Your plan keeps {limit:,} papers. Delete some or upgrade.")
            if matrix.papers >= MAX_PAPERS:
                raise InvalidInput(f"A matrix can have {MAX_PAPERS} papers. Start another one.")
            if usage.reading >= MAX_READING:
                raise TooManyRequests(f"{MAX_READING} papers are still being read. Try again in a moment.", 10)
            paper_id = await unit.store.add_paper(matrix_id, upload, actor)
            if paper_id is None:
                raise Conflict(f"{filename} is in this matrix already.")
            await unit.jobs.add(READ_JOB, {"paper_id": str(paper_id)}, org_id)
            return await _paper(unit.store, matrix_id, paper_id)

    async def rows(self, org_id: UUID, matrix_id: UUID, after: UUID | None, limit: int) -> list[Row]:
        async with self._units(org_id) as unit:
            await _matrix(unit.store, matrix_id)
            return await unit.store.rows(matrix_id, after, limit)

    async def paper(self, org_id: UUID, matrix_id: UUID, paper_id: UUID) -> Paper:
        async with self._units(org_id) as unit:
            return await _paper(unit.store, matrix_id, paper_id)

    async def rename_paper(self, org_id: UUID, matrix_id: UUID, paper_id: UUID, before: str, title: str) -> Paper:
        async with self._units(org_id) as unit:
            await _paper(unit.store, matrix_id, paper_id)
            if not await unit.store.rename_paper(matrix_id, paper_id, before, title):
                raise Conflict("Someone else changed this title. Open the paper again to see it.")
            return await _paper(unit.store, matrix_id, paper_id)

    async def delete_paper(self, org_id: UUID, matrix_id: UUID, paper_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete_paper(matrix_id, paper_id):
                raise NotFound(NO_PAPER)

    # Cells

    async def edit_cell(
        self, org_id: UUID, matrix_id: UUID, paper_id: UUID, column_id: UUID, revision: int, value: str, quote: str,
        actor: str,
    ) -> Cell:
        """A person's quote gets the same checks as the AI's. An edit takes an approval back."""
        async with self._units(org_id) as unit:
            paper = await _paper_with_column(unit.store, matrix_id, paper_id, column_id)
        if paper.status is not PaperStatus.READY:
            raise Conflict("This paper is not ready yet.")
        finding = await asyncio.to_thread(lambda: assess(value, quote, Source(paper.text)))
        async with self._units(org_id) as unit:
            cell = await unit.store.save_edit(paper_id, column_id, revision, finding, actor)
        if cell is None:
            raise Conflict(CELL_CHANGED)
        return cell

    async def approve(
        self, org_id: UUID, matrix_id: UUID, paper_id: UUID, column_id: UUID, revision: int, approved: bool,
        actor: str,
    ) -> Cell:
        async with self._units(org_id) as unit:
            paper = await _paper_with_column(unit.store, matrix_id, paper_id, column_id)
            if column_id not in paper.cells:
                raise NotFound("This cell is empty.")
            cell = await unit.store.approve(paper_id, column_id, revision, actor if approved else None)
        if cell is None:
            raise Conflict(CELL_CHANGED)
        return cell

    async def export(self, org_id: UUID, matrix_id: UUID, kind: ExportKind) -> AsyncIterator[str]:
        """In pages, so that a large matrix needs little memory."""
        matrix = await self.get(org_id, matrix_id)

        async def pages() -> AsyncIterator[str]:
            yield export.header(kind, matrix.columns)
            after: UUID | None = None
            while True:
                async with self._units(org_id) as unit:
                    page: Sequence[Row] = await unit.store.rows(matrix_id, after, EXPORT_PAGE)
                if not page:
                    return
                yield export.rows(kind, matrix.columns, [p for p in page if p.status is PaperStatus.READY])
                after = page[-1].id

        return pages()


def _clean_name(filename: str) -> str:
    name = "".join(c for c in filename.replace("\\", "/").rsplit("/", 1)[-1] if c.isprintable()).strip()
    return name[-200:] or "paper"


async def _matrix(store: MatrixStore, matrix_id: UUID) -> Matrix:
    matrix = await store.matrix(matrix_id)
    if matrix is None:
        raise NotFound(NO_MATRIX)
    return matrix


async def _paper(store: MatrixStore, matrix_id: UUID, paper_id: UUID) -> Paper:
    paper = await store.paper(matrix_id, paper_id)
    if paper is None:
        raise NotFound(NO_PAPER)
    return paper


async def _paper_with_column(store: MatrixStore, matrix_id: UUID, paper_id: UUID, column_id: UUID) -> Paper:
    matrix, paper = await _matrix(store, matrix_id), await _paper(store, matrix_id, paper_id)
    if all(c.id != column_id for c in matrix.columns):
        raise NotFound("There is no such column in this matrix.")
    return paper
