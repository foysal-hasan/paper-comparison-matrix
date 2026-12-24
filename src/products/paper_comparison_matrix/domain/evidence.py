"""The evidence for a cell. Its status is decided here, never by the AI."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from foundation.domain.quotes import Source, Span

MAX_VALUE, MAX_QUOTE = 1_000, 2_000
SHORTEST_QUOTE = 4
NUMBER = re.compile(r"(?<![\w.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|(?<![\w.])\.\d+")


class CellStatus(StrEnum):
    VERIFIED = "verified"  # The quote is in the paper and has every number of the value.
    UNVERIFIED = "unverified"
    NOT_REPORTED = "not_reported"
    NOT_FOUND = "not_found"  # by the text rules; the paper may still report it


@dataclass(frozen=True)
class Finding:
    value: str
    quote: str
    status: CellStatus
    note: str = ""
    span: Span | None = None  # Where the quote is in the text of the paper.


def assess(value: str, quote: str, source: Source) -> Finding:
    value, quote = value.strip(), quote.strip()
    if not value:
        return Finding(value, quote, CellStatus.NOT_REPORTED)
    if not quote:
        return Finding(value, quote, CellStatus.UNVERIFIED, "No supporting quote was given.")
    span = source.find(quote, SHORTEST_QUOTE)
    if span is None:
        return Finding(value, quote, CellStatus.UNVERIFIED, "The quote is not in the paper.")
    if missing := missing_numbers(value, source.text[span[0] : span[1]]):
        note = f"Not in the quote: {', '.join(missing)[:200]}."
        return Finding(value, quote, CellStatus.UNVERIFIED, note, span)
    return Finding(value, quote, CellStatus.VERIFIED, "", span)


def missing_numbers(value: str, quote: str) -> list[str]:
    return [f"{n:.15g}" for n in sorted(_numbers(value) - _numbers(quote))]


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}
