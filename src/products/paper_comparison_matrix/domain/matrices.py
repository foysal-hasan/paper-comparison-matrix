"""Matrices: a row for each paper, a column for each question, and a cell with evidence where they meet."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from foundation.domain.errors import InvalidInput
from foundation.domain.files import decode_text

from .evidence import Finding
from .rules import Rule

MAX_COLUMNS, MAX_PAPERS = 20, 200  # in one matrix
MAX_TITLE = 300
MAX_TEXT = 200_000
FEWEST_CHARACTERS = 50
TITLE = re.compile(r"^[ \t]*(?:title:|#{1,6}[ \t])[ \t]*(\S[^\n]*)$", re.IGNORECASE | re.MULTILINE)
TITLE_WITHIN = 5_000


@dataclass(frozen=True)
class NewColumn:
    name: str
    instruction: str
    rule: Rule | None = None


@dataclass(frozen=True)
class Column(NewColumn):
    id: UUID = field(kw_only=True)


DEFAULT_COLUMNS = (
    NewColumn("Method", "Study design and what was done, for example 'randomised trial of X against Y'", Rule.METHOD),
    NewColumn("Sample", "Who or what was studied, and how many", Rule.SAMPLE),
    NewColumn("Main result", "The main outcome with its effect size and uncertainty if reported", Rule.RESULT),
    NewColumn("Limitations", "Limits that the authors themselves state", Rule.LIMITATION),
)


class Origin(StrEnum):
    RULES = "rules"
    AI = "ai"
    PERSON = "person"


@dataclass(frozen=True)
class Cell:
    finding: Finding
    origin: Origin
    revision: int
    edited_by: str | None
    approved_by: str | None


class PaperStatus(StrEnum):
    READING = "reading"
    READY = "ready"
    FAILED = "failed"


class FillStatus(StrEnum):
    NONE = "none"
    WORKING = "working"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class Row:
    """A paper without its text."""

    id: UUID
    filename: str
    title: str
    status: PaperStatus
    note: str | None  # Why it could not be read, or which part was left out.
    fill_status: FillStatus
    fill_run: int
    fill_note: str | None
    added_by: str
    cells: Mapping[UUID, Cell]  # by column


@dataclass(frozen=True)
class Paper(Row):
    text: str


@dataclass(frozen=True)
class MatrixInfo:
    id: UUID
    name: str
    papers: int
    created_by: str
    created_at: datetime


@dataclass(frozen=True)
class Matrix(MatrixInfo):
    columns: Sequence[Column]


@dataclass(frozen=True)
class PaperText:
    title: str
    text: str
    note: str | None


def is_pdf(content: bytes) -> bool:
    return content.startswith(b"%PDF-")


def from_pdf(filename: str, pages: Sequence[str], page_count: int, cut: bool = False) -> PaperText:
    text = "\n\n".join(pages)
    if len("".join(text.split())) < FEWEST_CHARACTERS:
        raise InvalidInput("This PDF has no readable text. It may be a scan: run text recognition (OCR) on it first.")
    note = f"Only the first {len(pages)} of {page_count} pages were read." if page_count > len(pages) else None
    if cut and note is None:
        note = f"Only the first {MAX_TEXT:,} characters were read."
    # Words that were divided at the end of a line, with any of the three characters that PDFs use for it.
    text = re.sub(r"(?<=[a-zß-ÿ])[-\u2010\u00ad]\n(?=[a-zß-ÿ])", "", text)
    return _paper(filename, text, note)


def from_text(filename: str, content: bytes) -> PaperText:
    text = decode_text(content, filename)
    if not text.strip():
        raise InvalidInput(f"{filename} is empty.")
    return _paper(filename, text, None)


def _paper(filename: str, text: str, note: str | None) -> PaperText:
    text = text.replace("\r\n", "\n").replace("\x00", "")
    if len(text) > MAX_TEXT:
        note, text = f"Only the first {MAX_TEXT:,} characters were read.", text[:MAX_TEXT]
    titled = TITLE.search(text[:TITLE_WITHIN])
    title = titled[1].strip() if titled else re.sub(r"\.\w{1,5}$", "", filename)
    return PaperText(title[:MAX_TITLE], text, note)


def open_columns(
    columns: Sequence[Column], cells: Mapping[UUID, Cell], method: Origin, again: bool = False
) -> list[Column]:
    """What automatic filling may write: never what a person wrote or approved. Rules do not replace the AI's
    cells, and the AI replaces its own only when asked `again`, because every reading costs money."""
    kept = {Origin.PERSON} | (set() if method is Origin.AI and again else {Origin.AI})
    free = [c for c in columns if (cell := cells.get(c.id)) is None or not (cell.approved_by or cell.origin in kept)]
    return [c for c in free if c.rule] if method is Origin.RULES else free
