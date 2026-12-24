"""Connects the parts of the paper comparison matrix and hands them to the service."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from foundation.infrastructure.jobs import Job
from foundation.infrastructure.pdf import ChildProcessPdfReader
from foundation.services import ProductModule, Services

from .api.routes import build_router
from .application.filling import FILL_JOB, PRODUCT, READ_JOB, Filling
from .application.matrices import Matrices
from .domain.matrices import MAX_TEXT, Origin
from .infrastructure.store import PostgresMatrixUnits

DATA = Path(__file__).parent / "data"
MAX_PAGES = 50


def create(services: Services) -> ProductModule:
    units = PostgresMatrixUnits(services.database)
    filling = Filling(units, ChildProcessPdfReader(MAX_PAGES, MAX_TEXT), services.model)
    examples = [(f.name, f.read_bytes()) for f in sorted(DATA.glob("*.txt"))]

    async def read(job: Job) -> None:
        await filling.read(*_paper(job))

    async def read_failed(job: Job) -> None:
        await filling.fail_reading(*_paper(job))

    async def fill(job: Job) -> None:
        org_id, paper_id = _paper(job)
        await filling.fill(
            org_id, UUID(job.payload["matrix_id"]), paper_id, job.payload["run"], Origin(job.payload["method"]),
            job.payload["again"],
        )

    async def fill_failed(job: Job) -> None:
        await filling.fail_filling(*_paper(job), job.payload["run"])

    return ProductModule(
        slug=PRODUCT,
        name="Paper comparison matrix",
        summary="Compare research papers in one table, with the passage behind every cell.",
        router=build_router(Matrices(units), filling, examples),
        jobs={READ_JOB: read, FILL_JOB: fill},
        failed_jobs={READ_JOB: read_failed, FILL_JOB: fill_failed},
    )


def _paper(job: Job) -> tuple[UUID, UUID]:
    if job.org_id is None:
        raise ValueError(f"{job.kind} needs an organization")
    return job.org_id, UUID(job.payload["paper_id"])
