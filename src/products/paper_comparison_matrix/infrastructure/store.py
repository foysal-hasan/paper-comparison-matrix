"""Matrices in Postgres. Row-level security limits every query to one organization, and every query names it."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from foundation.infrastructure.database import Database, Row
from foundation.infrastructure.jobs import PostgresJobs
from foundation.infrastructure.organization_store import OrganizationStore
from products.paper_comparison_matrix.application.ports import Upload, Usage
from products.paper_comparison_matrix.domain.evidence import CellStatus, Finding
from products.paper_comparison_matrix.domain.matrices import (
    Cell,
    Column,
    FillStatus,
    Matrix,
    MatrixInfo,
    NewColumn,
    Origin,
    Paper,
    PaperStatus,
    PaperText,
)
from products.paper_comparison_matrix.domain.matrices import Row as PaperRow
from products.paper_comparison_matrix.domain.rules import Rule

INFO = """m.id, m.name, m.created_by, m.created_at, (SELECT count(*) FROM paper_comparison_matrix_papers p
    WHERE p.org_id = m.org_id AND p.matrix_id = m.id) AS papers"""
ROW = "id, filename, title, status, note, fill_status, fill_run, fill_note, added_by"
CELL = "value, quote, quote_start, quote_end, status, note, origin, revision, edited_by, approved_by"
FINDING = """value = %(value)s, quote = %(quote)s, quote_start = %(start)s, quote_end = %(end)s, status = %(status)s,
    note = %(note)s, origin = %(origin)s, edited_by = %(actor)s, approved_by = NULL"""
NEW_CELL = """INSERT INTO paper_comparison_matrix_cells AS c (org_id, paper_id, column_id, value, quote, quote_start,
      quote_end, status, note, origin, edited_by)
    VALUES (%(org)s, %(paper)s, %(column)s, %(value)s, %(quote)s, %(start)s, %(end)s, %(status)s, %(note)s,
      %(origin)s, %(actor)s)"""


class PostgresMatrices(OrganizationStore):
    async def lock(self) -> None:
        await self._one(
            "SELECT pg_advisory_xact_lock(hashtextextended('paper_comparison_matrix:' || %(org)s::text, 0))"
        )

    async def usage(self) -> Usage:
        row = await self._one(
            """SELECT (SELECT count(*) FROM paper_comparison_matrix_matrices WHERE org_id = %(org)s) AS matrices,
                      count(*) AS papers, count(*) FILTER (WHERE status = 'reading') AS reading
               FROM paper_comparison_matrix_papers WHERE org_id = %(org)s"""
        )
        return Usage(**row) if row else Usage(0, 0, 0)

    async def add_matrix(self, name: str, columns: Sequence[NewColumn], actor: str) -> UUID:
        row = await self._one(
            """INSERT INTO paper_comparison_matrix_matrices (org_id, name, created_by)
               VALUES (%(org)s, %(name)s, %(actor)s) RETURNING id""",
            name=name, actor=actor,
        )
        assert row is not None  # noqa: S101
        for column in columns:
            await self.add_column(row["id"], column)
        return row["id"]

    async def matrix(self, matrix_id: UUID) -> Matrix | None:
        row = await self._one(
            f"SELECT {INFO} FROM paper_comparison_matrix_matrices m WHERE m.org_id = %(org)s AND m.id = %(id)s",  # noqa: S608
            id=matrix_id,
        )
        if row is None:
            return None
        columns = await self._all(
            """SELECT id, name, instruction, rule FROM paper_comparison_matrix_columns
               WHERE org_id = %(org)s AND matrix_id = %(matrix)s ORDER BY id""",
            matrix=matrix_id,
        )
        return Matrix(**row, columns=[
            Column(c["name"], c["instruction"], Rule(c["rule"]) if c["rule"] else None, id=c["id"]) for c in columns
        ])

    async def page(self, before: UUID | None, limit: int) -> list[MatrixInfo]:
        older = " AND m.id < %(before)s" if before else ""
        rows = await self._all(
            f"""SELECT {INFO} FROM paper_comparison_matrix_matrices m WHERE m.org_id = %(org)s{older}
                ORDER BY m.id DESC LIMIT %(limit)s""",  # noqa: S608
            before=before, limit=limit,
        )
        return [MatrixInfo(**r) for r in rows]

    async def delete_matrix(self, matrix_id: UUID) -> bool:
        return await self._changed(
            "DELETE FROM paper_comparison_matrix_matrices WHERE org_id = %(org)s AND id = %(id)s", id=matrix_id
        )

    async def add_column(self, matrix_id: UUID, column: NewColumn) -> None:
        await self._changed(
            """INSERT INTO paper_comparison_matrix_columns (org_id, matrix_id, name, instruction, rule)
               VALUES (%(org)s, %(matrix)s, %(name)s, %(instruction)s, %(rule)s)""",
            matrix=matrix_id, name=column.name, instruction=column.instruction,
            rule=column.rule.value if column.rule else None,
        )

    async def delete_column(self, matrix_id: UUID, column_id: UUID) -> bool:
        return await self._changed(
            """DELETE FROM paper_comparison_matrix_columns
               WHERE org_id = %(org)s AND matrix_id = %(matrix)s AND id = %(id)s""",
            matrix=matrix_id, id=column_id,
        )

    # Papers

    async def add_paper(self, matrix_id: UUID, upload: Upload, actor: str) -> UUID | None:
        row = await self._one(
            """INSERT INTO paper_comparison_matrix_papers
                 (org_id, matrix_id, filename, title, sha256, upload, added_by)
               VALUES (%(org)s, %(matrix)s, %(name)s, %(name)s, %(sha256)s, %(content)s, %(actor)s)
               ON CONFLICT (matrix_id, sha256) WHERE status <> 'failed' DO NOTHING RETURNING id""",
            matrix=matrix_id, name=upload.filename, sha256=upload.sha256, content=upload.content, actor=actor,
        )
        return row["id"] if row else None

    async def rows(self, matrix_id: UUID, after: UUID | None, limit: int) -> list[PaperRow]:
        newer = " AND id > %(after)s" if after else ""
        rows = await self._all(
            f"""SELECT {ROW} FROM paper_comparison_matrix_papers
                WHERE org_id = %(org)s AND matrix_id = %(matrix)s{newer} ORDER BY id LIMIT %(limit)s""",  # noqa: S608
            matrix=matrix_id, after=after, limit=limit,
        )
        cells = await self._cells([r["id"] for r in rows])
        return [PaperRow(**_paper(r), cells=cells[r["id"]]) for r in rows]

    async def paper(self, matrix_id: UUID, paper_id: UUID) -> Paper | None:
        row = await self._one(
            f"""SELECT {ROW}, content AS text FROM paper_comparison_matrix_papers
                WHERE org_id = %(org)s AND matrix_id = %(matrix)s AND id = %(id)s""",  # noqa: S608
            matrix=matrix_id, id=paper_id,
        )
        return Paper(**_paper(row), cells=(await self._cells([paper_id]))[paper_id]) if row else None

    async def _cells(self, paper_ids: Sequence[UUID]) -> Mapping[UUID, dict[UUID, Cell]]:
        found: defaultdict[UUID, dict[UUID, Cell]] = defaultdict(dict)
        for row in await self._all(
            f"""SELECT paper_id, column_id, {CELL} FROM paper_comparison_matrix_cells
                WHERE org_id = %(org)s AND paper_id = ANY(%(papers)s)""",  # noqa: S608
            papers=list(paper_ids),
        ):
            found[row["paper_id"]][row["column_id"]] = _cell(row)
        return found

    async def rename_paper(self, matrix_id: UUID, paper_id: UUID, before: str, title: str) -> bool:
        return await self._changed(
            """UPDATE paper_comparison_matrix_papers SET title = %(title)s
               WHERE org_id = %(org)s AND matrix_id = %(matrix)s AND id = %(id)s AND title = %(before)s""",
            matrix=matrix_id, id=paper_id, before=before, title=title,
        )

    async def delete_paper(self, matrix_id: UUID, paper_id: UUID) -> bool:
        return await self._changed(
            """DELETE FROM paper_comparison_matrix_papers
               WHERE org_id = %(org)s AND matrix_id = %(matrix)s AND id = %(id)s""",
            matrix=matrix_id, id=paper_id,
        )

    async def upload(self, paper_id: UUID) -> Upload | None:
        row = await self._one(
            """SELECT filename, sha256, upload AS content FROM paper_comparison_matrix_papers
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'reading'""",
            id=paper_id,
        )
        return Upload(**row) if row else None

    async def finish_reading(self, paper_id: UUID, text: PaperText) -> bool:
        return await self._changed(
            """UPDATE paper_comparison_matrix_papers SET status = 'ready', title = %(title)s, content = %(text)s,
               note = %(note)s, upload = NULL WHERE org_id = %(org)s AND id = %(id)s AND status = 'reading'""",
            id=paper_id, title=text.title, text=text.text, note=text.note,
        )

    async def fail_reading(self, paper_id: UUID, error: str) -> bool:
        return await self._changed(
            """UPDATE paper_comparison_matrix_papers SET status = 'failed', note = %(error)s, upload = NULL
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'reading'""",
            id=paper_id, error=error,
        )

    # Filling

    async def start_filling(self, matrix_id: UUID, paper_id: UUID | None) -> list[tuple[UUID, int]]:
        only = " AND id = %(paper)s" if paper_id else ""
        rows = await self._all(
            f"""UPDATE paper_comparison_matrix_papers SET fill_status = 'working', fill_run = fill_run + 1,
                fill_note = NULL WHERE org_id = %(org)s AND matrix_id = %(matrix)s AND status = 'ready'
                  AND fill_status <> 'working'{only} RETURNING id, fill_run""",  # noqa: S608
            matrix=matrix_id, paper=paper_id,
        )
        return [(r["id"], r["fill_run"]) for r in rows]

    async def finish_filling(self, paper_id: UUID, run: int, note: str | None) -> bool:
        return await self._end_filling(paper_id, run, FillStatus.DONE, note)

    async def fail_filling(self, paper_id: UUID, run: int, error: str) -> bool:
        return await self._end_filling(paper_id, run, FillStatus.FAILED, error)

    async def _end_filling(self, paper_id: UUID, run: int, status: FillStatus, note: str | None) -> bool:
        return await self._changed(
            """UPDATE paper_comparison_matrix_papers SET fill_status = %(status)s, fill_note = %(note)s
               WHERE org_id = %(org)s AND id = %(id)s AND fill_run = %(run)s AND fill_status = 'working'""",
            id=paper_id, run=run, status=status.value, note=note,
        )

    async def save_automatic(self, paper_id: UUID, origin: Origin, findings: Mapping[UUID, Finding]) -> None:
        columns = await self._all(
            """SELECT id FROM paper_comparison_matrix_columns WHERE org_id = %(org)s AND id = ANY(%(ids)s)
               ORDER BY id FOR KEY SHARE""",
            ids=list(findings),
        )
        for column in columns:
            await self._changed(
                f"""{NEW_CELL} ON CONFLICT (paper_id, column_id) DO UPDATE SET {FINDING}, revision = c.revision + 1
                    WHERE c.org_id = %(org)s AND c.approved_by IS NULL AND c.origin <> 'person'""",
                paper=paper_id, column=column["id"], **_values(findings[column["id"]], origin, None),
            )

    async def save_edit(
        self, paper_id: UUID, column_id: UUID, revision: int, finding: Finding, actor: str
    ) -> Cell | None:
        change = (
            f"""UPDATE paper_comparison_matrix_cells SET {FINDING}, revision = revision + 1
                WHERE org_id = %(org)s AND paper_id = %(paper)s AND column_id = %(column)s
                  AND revision = %(revision)s""" if revision else f"{NEW_CELL} ON CONFLICT DO NOTHING"  # noqa: S608
        )
        row = await self._one(
            f"{change} RETURNING {CELL}", paper=paper_id, column=column_id, revision=revision,
            **_values(finding, Origin.PERSON, actor),
        )
        return _cell(row) if row else None

    async def approve(self, paper_id: UUID, column_id: UUID, revision: int, actor: str | None) -> Cell | None:
        row = await self._one(
            f"""UPDATE paper_comparison_matrix_cells SET approved_by = %(actor)s, revision = revision + 1
                WHERE org_id = %(org)s AND paper_id = %(paper)s AND column_id = %(column)s AND revision = %(revision)s
                RETURNING {CELL}""",  # noqa: S608
            paper=paper_id, column=column_id, revision=revision, actor=actor,
        )
        return _cell(row) if row else None


def _paper(row: Row) -> Row:
    return row | {"status": PaperStatus(row["status"]), "fill_status": FillStatus(row["fill_status"])}


def _cell(row: Row) -> Cell:
    span = None if row["quote_start"] is None else (row["quote_start"], row["quote_end"])
    finding = Finding(row["value"], row["quote"], CellStatus(row["status"]), row["note"], span)
    return Cell(finding, Origin(row["origin"]), row["revision"], row["edited_by"], row["approved_by"])


def _values(finding: Finding, origin: Origin, actor: str | None) -> Row:
    start, end = finding.span or (None, None)
    return {
        "value": finding.value, "quote": finding.quote, "start": start, "end": end, "status": finding.status.value,
        "note": finding.note, "origin": origin.value, "actor": actor,
    }


@dataclass(frozen=True)
class MatrixSession:
    store: PostgresMatrices
    jobs: PostgresJobs


class PostgresMatrixUnits:
    def __init__(self, database: Database):
        self._database = database

    @asynccontextmanager
    async def __call__(self, org_id: UUID) -> AsyncIterator[MatrixSession]:
        async with self._database.transaction(org_id) as connection:
            yield MatrixSession(PostgresMatrices(connection, org_id), PostgresJobs(connection))
