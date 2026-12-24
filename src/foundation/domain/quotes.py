"""Finding the passage that a quote was copied from, and the sentences of a text, with their positions."""

from __future__ import annotations

import re

FOLDED = {
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
}
SENTENCE_END = re.compile(r"[.!?][\"')\]]*\s+(?=[\"'(\[]*[A-Z0-9\[@])|\n\s*\n")
ABBREVIATION = re.compile(r"\b(?:et al|e\.g|i\.e|vs|cf|figs?|eq|dr|prof|approx|no|ca|st)\.$", re.IGNORECASE)
LONGEST_ABBREVIATION = 8  # with the full stop and the character before it

type Span = tuple[int, int]


class Source:
    """A text to look quotes up in. Case, spacing, ligatures and the style of quotes and dashes do not matter."""

    def __init__(self, text: str):
        self.text = text
        self._folded, self._positions = _fold(text)

    def find(self, quote: str, shortest: int = 12) -> Span | None:
        """Where the quote is in the text, as whole words. Quotes under `shortest` characters prove nothing."""
        wanted = _fold(quote)[0].strip()
        if not wanted or len(wanted) < shortest:
            return None
        start = r"(?<![^\W_])" if wanted[0].isalnum() else ""
        end = r"(?![^\W_])" if wanted[-1].isalnum() else ""
        match = re.search(start + re.escape(wanted) + end, self._folded)
        return (self._positions[match.start()], self._positions[match.end() - 1] + 1) if match else None


def _fold(text: str) -> tuple[str, list[int]]:
    """The simplified text, and the position in the original of each of its characters."""
    characters: list[str] = []
    positions: list[int] = []
    space = False
    for position, character in enumerate(text):
        if character.isspace():
            if not space:
                characters.append(" ")
                positions.append(position)
            space = True
            continue
        space = False
        simple = FOLDED.get(character, character).lower()
        characters.append(simple)
        positions += [position] * len(simple)
    return "".join(characters), positions


def sentences(text: str) -> list[Span]:
    """Where each sentence starts and ends. Blank lines end one too; common abbreviations do not."""
    spans, start = [], 0
    for match in SENTENCE_END.finditer(text):
        before = text[max(start, match.start() - LONGEST_ABBREVIATION) : match.start() + 1]
        if match[0].count("\n") < 2 and ABBREVIATION.search(before):
            continue
        spans.append((start, match.end()))
        start = match.end()
    spans.append((start, len(text)))
    return [trimmed for span in spans if (trimmed := _trim(text, span))]


def _trim(text: str, span: Span) -> Span | None:
    part = text[span[0] : span[1]]
    kept = part.strip()
    start = span[0] + len(part) - len(part.lstrip())
    return (start, start + len(kept)) if kept else None
