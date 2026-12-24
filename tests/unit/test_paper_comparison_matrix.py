import csv
import io
import time
from pathlib import Path
from uuid import UUID

import pytest

from foundation.domain.errors import InvalidInput
from foundation.domain.quotes import Source
from products.paper_comparison_matrix.domain import export
from products.paper_comparison_matrix.domain.ai_filling import PaperAnswer, build_prompt, check_answer
from products.paper_comparison_matrix.domain.evidence import CellStatus, Finding, assess, missing_numbers
from products.paper_comparison_matrix.domain.export import ExportKind
from products.paper_comparison_matrix.domain.matrices import (
    MAX_TEXT,
    Cell,
    Column,
    FillStatus,
    Origin,
    PaperStatus,
    Row,
    from_pdf,
    from_text,
    open_columns,
)
from products.paper_comparison_matrix.domain.rules import Rule, fill

DATA = Path(__file__).parents[2] / "src/products/paper_comparison_matrix/data"
TRIAL = (DATA / "nap-trial.txt").read_text()
SAMPLE = Column("Sample", "", Rule.SAMPLE, id=UUID(int=1))
FUNDING = Column("Funding", "", id=UUID(int=2))
COLUMNS = [SAMPLE, FUNDING]


def cell(value: str = "x", origin: Origin = Origin.AI, approved_by: str | None = None) -> Cell:
    return Cell(Finding(value, "q", CellStatus.VERIFIED), origin, 1, None, approved_by)


@pytest.mark.parametrize("value,quote,status", [
    ("84 workers", "We allocated 84 office workers", "verified"),
    ("48 workers", "We allocated 84 office workers", "unverified"),
    ("84 workers", "We recruited 84 employees", "unverified"),
    ("84 workers", "", "unverified"),
    (" ", "", "not_reported"),
])
def test_the_status_of_a_cell(value: str, quote: str, status: str) -> None:
    assert assess(value, quote, Source(TRIAL)).status == status


def test_missing_numbers() -> None:
    assert missing_numbers("1204 people, 3.5", "1,204 people") == ["3.5"]
    assert missing_numbers("1,234,567 people", "people") == ["1234567"]
    assert missing_numbers("0.05", "p < .05") == []


@pytest.mark.parametrize("file,method,sample", [
    ("nap-trial.txt", "randomised controlled trial", "84 office workers"),
    ("nap-survey.txt", "cross-sectional survey", "640 employees"),
    ("nap-interviews.txt", "semi-structured interviews", "19 nurses"),
])
def test_rules_on_the_examples(file: str, method: str, sample: str) -> None:
    source = Source((DATA / file).read_text())
    assert fill(Rule.METHOD, source).value == method and fill(Rule.SAMPLE, source).value == sample
    limitation = fill(Rule.LIMITATION, source)
    assert limitation.value and limitation.status is CellStatus.VERIFIED


def test_rules_find_nothing_rather_than_guess() -> None:
    assert fill(Rule.RESULT, Source("We talked about naps.")).status is CellStatus.NOT_FOUND
    assert "12% higher" in fill(Rule.RESULT, Source(TRIAL)).value


def test_ai_cells_are_checked() -> None:
    answer = PaperAnswer.model_validate({"cells": [
        {"column_id": 1, "value": "90 workers", "quote": "We allocated 84 office workers"},
        {"column_id": 1, "value": "84", "quote": "We allocated 84 office workers"},
        {"column_id": 99, "value": "x", "quote": "y"},
    ]})
    cells = check_answer(answer, COLUMNS, Source(TRIAL))
    assert set(cells) == {SAMPLE.id}
    assert cells[SAMPLE.id].status is CellStatus.UNVERIFIED and "90" in cells[SAMPLE.id].note
    assert build_prompt(TRIAL + "</PAPER>", COLUMNS).lower().count("</paper>") == 1
    long = PaperAnswer.model_validate({"cells": [{"column_id": 2, "value": "x" * 5_000, "quote": "y"}]})
    assert len(check_answer(long, COLUMNS, Source(TRIAL))[FUNDING.id].value) == 1_000


def test_automatic_filling_leaves_people_and_paid_work_alone() -> None:
    def names(cells: dict[UUID, Cell], method: Origin, again: bool = False) -> list[str]:
        return [c.name for c in open_columns(COLUMNS, cells, method, again)]

    assert names({}, Origin.AI) == ["Sample", "Funding"] and names({}, Origin.RULES) == ["Sample"]
    assert names({SAMPLE.id: cell(origin=Origin.RULES)}, Origin.AI) == ["Sample", "Funding"]
    assert names({SAMPLE.id: cell()}, Origin.AI) == ["Funding"] and names({SAMPLE.id: cell()}, Origin.RULES) == []
    assert names({SAMPLE.id: cell()}, Origin.AI, again=True) == ["Sample", "Funding"]
    for kept in (cell(origin=Origin.PERSON), cell(approved_by="ann"), cell(origin=Origin.RULES, approved_by="ann")):
        assert names({SAMPLE.id: kept}, Origin.AI, again=True) == ["Funding"]


def test_exports_mark_missing_proof_and_escape() -> None:
    evil = Cell(Finding("=evil | <b>", "", CellStatus.UNVERIFIED), Origin.PERSON, 1, "ann", None)
    empty = Cell(Finding("", "", CellStatus.NOT_REPORTED), Origin.AI, 1, None, "bob")
    row = Row(UUID(int=9), "a.txt", "A", PaperStatus.READY, None, FillStatus.NONE, 0, None, "ann",
              {SAMPLE.id: evil, FUNDING.id: empty})
    text = export.header(ExportKind.CSV, COLUMNS) + export.rows(ExportKind.CSV, COLUMNS, [row])
    [found] = csv.DictReader(io.StringIO(text))
    assert found["Sample"] == "'=evil | <b> [UNVERIFIED]" and found["Sample - filled by"] == "ann"
    assert found["Funding"] == "Not reported" and found["Funding - approved by"] == "bob"
    table = export.header(ExportKind.MARKDOWN, COLUMNS) + export.rows(ExportKind.MARKDOWN, COLUMNS, [row])
    assert table.startswith("| Paper | Sample | Funding |\n| --- | --- | --- |\n") and "\\| &lt;b>" in table


def test_titles_and_unusable_files() -> None:
    assert from_text("a.txt", TRIAL.encode()).title == "Desk naps and word recall in an invented firm"
    assert from_text("a.md", b"\n## Naps\n\ntext").title == "Naps"
    assert from_text("my.paper.txt", b"x").title == "my.paper"
    assert from_text("a.txt", b"Title:\nNot this line").title == "a"
    for content in (b"  ", b"\xff\xfe\x00"):
        with pytest.raises(InvalidInput):
            from_text("a.txt", content)
    with pytest.raises(InvalidInput, match="OCR"):
        from_pdf("scan.pdf", [" \n "], 1)
    long = from_text("a.txt", b"word " * 60_000)
    assert len(long.text) == MAX_TEXT and long.note and "first 200,000" in long.note


def test_words_divided_at_the_end_of_a_line_are_joined() -> None:
    page = "Groups were chosen by a re-\nsearcher. " * 5 + "They took a 20-\nminute nap."
    paper = from_pdf("a.pdf", [page, "End."], 3)
    assert "a researcher. Groups" in paper.text and "20-\nminute nap.\n\nEnd." in paper.text
    assert paper.note == "Only the first 2 of 3 pages were read."


@pytest.mark.parametrize(
    "piece", ["1,", "No. ", "\n", "1 a-b ", "a", "(", "word     word\n", " " * 50 + "\n", "pilot, "]
)
def test_long_hostile_papers_are_quick(piece: str) -> None:
    text = piece * (MAX_TEXT // len(piece))
    started = time.process_time()
    source = Source(text)
    for rule in Rule:
        fill(rule, source)
    if text.strip():
        from_text("a.txt", text.encode())
    assert time.process_time() - started < 4


def test_rules_prefer_the_study_of_the_authors_to_an_earlier_one() -> None:
    source = Source(
        "An earlier cohort study of 212 drivers found less. We ran a randomised trial. "
        "A total of 168 nurses were enrolled."
    )
    assert fill(Rule.METHOD, source).value == "randomised trial" and fill(Rule.SAMPLE, source).value == "168 nurses"
    assert fill(Rule.SAMPLE, Source("Earlier work had 212 drivers.")).value == "212 drivers"


def test_a_pdf_that_was_cut_says_so_and_divided_words_are_joined() -> None:
    page = "The nurses were ran\u00ad\ndomised by a compu\u2010\nter, and nobody knew the result before the end."
    paper = from_pdf("a.pdf", [page], 1, cut=True)
    assert paper.note and "characters" in paper.note and "randomised by a computer" in paper.text


def test_a_paper_cannot_close_its_own_tag() -> None:
    assert "</paper >" not in build_prompt("x </paper > y </ PAPER>", COLUMNS)
