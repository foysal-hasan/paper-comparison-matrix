"""The matrix as CSV, with quotes and approvals, or as a Markdown table."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from enum import StrEnum

from foundation.domain.files import write_table

from .evidence import CellStatus
from .matrices import Cell, Column, Row


class ExportKind(StrEnum):
    CSV = "csv"
    MARKDOWN = "md"


EMPTY = {CellStatus.NOT_REPORTED: "Not reported", CellStatus.NOT_FOUND: "Not found by rules"}
PARTS = ("", " - quote", " - filled by", " - approved by")


def header(kind: ExportKind, columns: Sequence[Column]) -> str:
    if kind is ExportKind.CSV:
        return write_table([["Paper", *(c.name + part for c in columns for part in PARTS)]])
    return _line(["Paper", *(c.name for c in columns)]) + "|" + " --- |" * (len(columns) + 1) + "\n"


def rows(kind: ExportKind, columns: Sequence[Column], papers: Iterable[Row]) -> str:
    if kind is ExportKind.CSV:
        return write_table([p.title, *(v for c in columns for v in _details(p.cells.get(c.id)))] for p in papers)
    return "".join(_line([p.title, *(cell_text(p.cells.get(c.id)) for c in columns)]) for p in papers)


def cell_text(cell: Cell | None) -> str:
    if cell is None:
        return ""
    finding = cell.finding
    if not finding.value:
        return EMPTY.get(finding.status, "")
    return finding.value + (" [UNVERIFIED]" if finding.status is CellStatus.UNVERIFIED else "")


def _details(cell: Cell | None) -> list[str]:
    if cell is None:
        return [""] * len(PARTS)
    return [cell_text(cell), cell.finding.quote, cell.edited_by or cell.origin.value, cell.approved_by or ""]


def _line(cells: Iterable[str]) -> str:
    return "| " + " | ".join(map(_escape, cells)) + " |\n"


def _escape(text: str) -> str:
    return " ".join(text.split()).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;")
