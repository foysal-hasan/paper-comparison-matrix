"""HTTP routes. They translate between JSON and the use cases, and nothing else."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import StreamingResponse

from foundation.api.dependencies import PrincipalDep
from products.paper_comparison_matrix.application.filling import Filling
from products.paper_comparison_matrix.application.matrices import Matrices
from products.paper_comparison_matrix.domain.export import ExportKind

from .schemas import (
    ApprovalIn,
    CellIn,
    CellOut,
    ColumnIn,
    FillIn,
    FillOut,
    MatrixIn,
    MatrixInfoOut,
    MatrixOut,
    PaperOut,
    RowOut,
    TitleIn,
)

Limit = Annotated[int, Query(ge=1, le=100)]
RowLimit = Annotated[int, Query(ge=1, le=50)]
Before = Annotated[UUID | None, Query(description="Return matrices older than this id")]
After = Annotated[UUID | None, Query(description="Continue after the paper with this id")]
MEDIA = {ExportKind.CSV: "text/csv", ExportKind.MARKDOWN: "text/markdown"}


def build_router(matrices: Matrices, filling: Filling, examples: list[tuple[str, bytes]]) -> APIRouter:
    router = APIRouter(tags=["Paper comparison matrix"])

    @router.post("/matrices", status_code=201)
    async def add(body: MatrixIn, who: PrincipalDep) -> MatrixOut:
        """Starts with four columns that text rules can fill: method, sample, main result and limitations."""
        return MatrixOut.model_validate(await matrices.add(who.org_id, body.name, who.actor))

    @router.post("/matrices/example", status_code=201)
    async def add_example(who: PrincipalDep) -> MatrixOut:
        """Three invented papers about naps at work."""
        matrix = await matrices.add(who.org_id, "Naps at work (invented)", who.actor)
        for filename, content in examples:
            await matrices.add_paper(who.org_id, matrix.id, filename, content, who.actor)
        return MatrixOut.model_validate(await matrices.get(who.org_id, matrix.id))

    @router.get("/matrices")
    async def page(who: PrincipalDep, before: Before = None, limit: Limit = 50) -> list[MatrixInfoOut]:
        """The newest first, without their papers."""
        return [MatrixInfoOut.model_validate(m) for m in await matrices.page(who.org_id, before, limit)]

    @router.get("/matrices/{matrix_id}")
    async def get(matrix_id: UUID, who: PrincipalDep) -> MatrixOut:
        """A matrix with its columns. Read its papers and cells separately."""
        return MatrixOut.model_validate(await matrices.get(who.org_id, matrix_id))

    @router.delete("/matrices/{matrix_id}", status_code=204)
    async def delete(matrix_id: UUID, who: PrincipalDep) -> None:
        """Also deletes its papers and cells."""
        await matrices.delete(who.org_id, matrix_id)

    @router.post("/matrices/{matrix_id}/columns", status_code=201)
    async def add_column(matrix_id: UUID, body: ColumnIn, who: PrincipalDep) -> MatrixOut:
        """A question for every paper. It is filled by the AI or by hand."""
        return MatrixOut.model_validate(await matrices.add_column(who.org_id, matrix_id, body.column()))

    @router.delete("/matrices/{matrix_id}/columns/{column_id}")
    async def delete_column(matrix_id: UUID, column_id: UUID, who: PrincipalDep) -> MatrixOut:
        """Also deletes the cells of this column."""
        return MatrixOut.model_validate(await matrices.delete_column(who.org_id, matrix_id, column_id))

    @router.post("/matrices/{matrix_id}/fill", status_code=202)
    async def fill(matrix_id: UUID, body: FillIn, who: PrincipalDep) -> FillOut:
        """Fills cells in the background: read the papers until no `fill_status` is `working`. Cells that a
        person wrote or approved are kept. `ai` sends the text of the papers to the AI provider."""
        return FillOut(papers=await filling.start(who.org_id, matrix_id, body.origin, body.paper_id, body.again))

    @router.get("/matrices/{matrix_id}/export.{kind}", response_class=StreamingResponse)
    async def export(matrix_id: UUID, kind: ExportKind, who: PrincipalDep) -> StreamingResponse:
        """Cells without proof are marked [UNVERIFIED]. The CSV also has quotes and approvals."""
        return StreamingResponse(
            await matrices.export(who.org_id, matrix_id, kind), media_type=f"{MEDIA[kind]}; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="matrix.{kind.value}"'},
        )

    @router.post("/matrices/{matrix_id}/papers", status_code=202)
    async def add_paper(matrix_id: UUID, file: Annotated[UploadFile, File()], who: PrincipalDep) -> RowOut:
        """One PDF, .txt or .md file. It is read in the background: read the paper until its status is no
        longer `reading`."""
        content = await file.read()
        return RowOut.of(
            await matrices.add_paper(who.org_id, matrix_id, file.filename or "paper", content, who.actor)
        )

    @router.get("/matrices/{matrix_id}/papers")
    async def list_papers(
        matrix_id: UUID, who: PrincipalDep, after: After = None, limit: RowLimit = 25
    ) -> list[RowOut]:
        """The rows of the matrix with their cells, without the text of the papers."""
        return [RowOut.of(r) for r in await matrices.rows(who.org_id, matrix_id, after, limit)]

    @router.get("/matrices/{matrix_id}/papers/{paper_id}")
    async def get_paper(matrix_id: UUID, paper_id: UUID, who: PrincipalDep) -> PaperOut:
        """One row with the text of the paper."""
        return PaperOut.of(await matrices.paper(who.org_id, matrix_id, paper_id))

    @router.put("/matrices/{matrix_id}/papers/{paper_id}")
    async def rename_paper(matrix_id: UUID, paper_id: UUID, body: TitleIn, who: PrincipalDep) -> RowOut:
        """Fails if somebody else changed the title since you saw it."""
        return RowOut.of(
            await matrices.rename_paper(who.org_id, matrix_id, paper_id, body.before, body.title)
        )

    @router.delete("/matrices/{matrix_id}/papers/{paper_id}", status_code=204)
    async def delete_paper(matrix_id: UUID, paper_id: UUID, who: PrincipalDep) -> None:
        """Also deletes its text and cells."""
        await matrices.delete_paper(who.org_id, matrix_id, paper_id)

    @router.put("/matrices/{matrix_id}/papers/{paper_id}/cells/{column_id}")
    async def edit_cell(
        matrix_id: UUID, paper_id: UUID, column_id: UUID, body: CellIn, who: PrincipalDep
    ) -> CellOut:
        """Your quote gets the same checks as the AI's. An edit takes an approval back."""
        return CellOut.of(await matrices.edit_cell(
            who.org_id, matrix_id, paper_id, column_id, body.revision, body.value, body.quote, who.actor
        ))

    @router.put("/matrices/{matrix_id}/papers/{paper_id}/cells/{column_id}/approval")
    async def approve(
        matrix_id: UUID, paper_id: UUID, column_id: UUID, body: ApprovalIn, who: PrincipalDep
    ) -> CellOut:
        """Approves a cell as you saw it, or takes the approval back."""
        return CellOut.of(await matrices.approve(
            who.org_id, matrix_id, paper_id, column_id, body.revision, body.approved, who.actor
        ))

    return router
