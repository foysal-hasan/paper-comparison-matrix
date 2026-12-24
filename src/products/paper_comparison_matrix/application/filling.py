"""Background jobs: reading a file into text, and filling the row of one paper with text rules or AI."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from uuid import UUID

from foundation.application.ports import LanguageModel, PdfReader
from foundation.domain.errors import Conflict, InvalidInput, LimitReached, NotFound, Unavailable
from foundation.domain.quotes import Source
from products.paper_comparison_matrix.domain.ai_filling import INSTRUCTIONS, PaperAnswer, build_prompt, check_answer
from products.paper_comparison_matrix.domain.evidence import Finding
from products.paper_comparison_matrix.domain.matrices import (
    Column,
    FillStatus,
    Origin,
    PaperText,
    from_pdf,
    from_text,
    is_pdf,
    open_columns,
)
from products.paper_comparison_matrix.domain.rules import fill

from .ports import MatrixUnits, Upload

PRODUCT = "paper-comparison-matrix"
READ_JOB = "paper_comparison_matrix.read"
FILL_JOB = "paper_comparison_matrix.fill"
NO_MATRIX = "There is no such matrix."


class Filling:
    def __init__(self, units: MatrixUnits, pdf: PdfReader, model: LanguageModel):
        self._units, self._pdf, self._model = units, pdf, model

    async def read(self, org_id: UUID, paper_id: UUID) -> None:
        async with self._units(org_id) as unit:
            upload = await unit.store.upload(paper_id)
        if upload is None:
            return
        try:
            text = await self._text(upload)
        except InvalidInput as e:
            await self.fail_reading(org_id, paper_id, e.message)
            return
        async with self._units(org_id) as unit:
            await unit.store.finish_reading(paper_id, text)

    async def fail_reading(
        self, org_id: UUID, paper_id: UUID, error: str = "The app failed while reading this paper."
    ) -> None:
        async with self._units(org_id) as unit:
            await unit.store.fail_reading(paper_id, error)

    async def _text(self, upload: Upload) -> PaperText:
        if not is_pdf(upload.content):
            return await asyncio.to_thread(from_text, upload.filename, upload.content)
        pdf = await self._pdf.read(upload.content)
        return await asyncio.to_thread(from_pdf, upload.filename, pdf.pages, pdf.page_count, pdf.cut)

    async def start(self, org_id: UUID, matrix_id: UUID, method: Origin, paper_id: UUID | None, again: bool) -> int:
        """One job for each paper. Returns how many were started."""
        async with self._units(org_id) as unit:
            matrix = await unit.store.matrix(matrix_id)
            if matrix is None:
                raise NotFound(NO_MATRIX)
            if paper_id and await unit.store.paper(matrix_id, paper_id) is None:
                raise NotFound("There is no such paper in this matrix.")
            if not open_columns(matrix.columns, {}, method):
                raise InvalidInput(
                    "The text rules only fill the first four columns, and those were removed."
                    if method is Origin.RULES else "Add a column first."
                )
            started = await unit.store.start_filling(matrix_id, paper_id)
            if not started:
                raise Conflict("No paper is ready to be filled. Wait until papers are read and filled.")
            for paper, run in started:
                payload = {
                    "matrix_id": str(matrix_id), "paper_id": str(paper), "run": run, "method": method.value,
                    "again": again,
                }
                await unit.jobs.add(FILL_JOB, payload, org_id)
        return len(started)

    async def fill(
        self, org_id: UUID, matrix_id: UUID, paper_id: UUID, run: int, method: Origin, again: bool
    ) -> None:
        async with self._units(org_id) as unit:
            matrix, paper = await unit.store.matrix(matrix_id), await unit.store.paper(matrix_id, paper_id)
            plan = await unit.store.plan()
        if matrix is None or paper is None or paper.fill_status is not FillStatus.WORKING or paper.fill_run != run:
            return
        columns = open_columns(matrix.columns, paper.cells, method, again)
        note = None
        try:
            if not columns:
                findings: dict[UUID, Finding] = {}
            elif method is Origin.RULES:
                findings = await asyncio.to_thread(_with_rules, paper.text, columns)
            else:
                findings = await self._with_ai(org_id, plan, paper.text, columns)
                if missing := [c.name for c in columns if c.id not in findings]:
                    note = f"The AI returned no answer for: {', '.join(missing)}."
        except (LimitReached, Unavailable) as e:
            await self.fail_filling(org_id, paper_id, run, e.message)
            return
        async with self._units(org_id) as unit:
            if await unit.store.finish_filling(paper_id, run, note):
                await unit.store.save_automatic(paper_id, method, findings)

    async def fail_filling(
        self, org_id: UUID, paper_id: UUID, run: int, error: str = "The app failed while filling this row."
    ) -> None:
        async with self._units(org_id) as unit:
            await unit.store.fail_filling(paper_id, run, error)

    async def _with_ai(self, org_id: UUID, plan: str, text: str, columns: Sequence[Column]) -> dict[UUID, Finding]:
        answer = await self._model.structured(
            org_id=org_id, plan=plan, product=PRODUCT, system=INSTRUCTIONS, prompt=build_prompt(text, columns),
            schema=PaperAnswer,
        )
        return await asyncio.to_thread(lambda: check_answer(answer, columns, Source(text)))


def _with_rules(text: str, columns: Sequence[Column]) -> dict[UUID, Finding]:
    source = Source(text)
    return {c.id: fill(c.rule, source) for c in columns if c.rule}
