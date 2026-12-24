import asyncio
import csv
import io
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from pypdf import PdfWriter

from foundation.domain.errors import Unavailable
from foundation.domain.plans import PLANS
from foundation.domain.quotes import Source
from foundation.infrastructure.jobs import MAX_ATTEMPTS
from foundation.infrastructure.pdf import ChildProcessPdfReader
from products.paper_comparison_matrix.domain.matrices import MAX_TEXT, from_pdf
from products.paper_comparison_matrix.module import MAX_PAGES
from tests.conftest import World

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
BASE = "/api/v1/paper-comparison-matrix/matrices"
DATA = Path(__file__).parents[2] / "src/products/paper_comparison_matrix/data"
TRIAL = (DATA / "nap-trial.txt").read_bytes()
TABLES = ("matrices", "columns", "papers", "cells")
LEFT = ["Methods. This was a randomised controlled", "trial. We allocated 84 office workers to a",
        "20-minute nap or to quiet rest."]
RIGHT = ["Results. Word recall was 12% higher in the", "nap group than in the rest group (95% CI 3%", "to 21%)."]


def written(x: int, y: int, lines: list[str]) -> str:
    shown = " ".join("({}) Tj T*".format(line.replace("(", r"\(").replace(")", r"\)")) for line in lines)
    return f"BT /F1 9 Tf 12 TL {x} {y} Td {shown} ET"


def two_column_pdf() -> bytes:
    return pdf(written(50, 740, LEFT), written(320, 740, RIGHT))


def pdf(*parts: str) -> bytes:
    content = " ".join(parts).encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(content), content),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    body, offsets = b"%PDF-1.4\n", []
    for number, item in enumerate(objects, 1):
        offsets.append(len(body))
        body += b"%d 0 obj%s\nendobj\n" % (number, item)
    table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return body + b"xref\n0 6\n0000000000 65535 f \n%strailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (
        table, len(body))


def blank_pdf() -> bytes:
    writer, buffer = PdfWriter(), io.BytesIO()
    writer.add_blank_page(200, 200)
    writer.write(buffer)
    return buffer.getvalue()


async def send(client: httpx.AsyncClient, url: str, name: str, content: bytes) -> httpx.Response:
    return await client.post(f"{url}/papers", files={"file": (name, content)})


async def ready(world: World, client: httpx.AsyncClient, content: bytes = TRIAL) -> tuple[str, str, dict[str, str]]:
    """The address of a matrix with one paper, the address of the paper, and the columns by name."""
    matrix = (await client.post(BASE, json={"name": "Naps"})).json()
    url = f"{BASE}/{matrix['id']}"
    response = await send(client, url, "trial.pdf" if content.startswith(b"%PDF") else "trial.txt", content)
    assert response.status_code == 202, response.text
    await world.work()
    return url, f"{url}/papers/{response.json()['id']}", {c["name"]: c["id"] for c in matrix["columns"]}


async def fill(world: World, client: httpx.AsyncClient, url: str, method: str, **options: Any) -> None:
    response = await client.post(f"{url}/fill", json={"method": method} | options)
    assert response.status_code == 202, response.text
    await world.work()


def answer(*cells: tuple[int, str, str]) -> dict[str, Any]:
    return {"cells": [{"column_id": n, "value": v, "quote": q} for n, v, q in cells]}


async def test_the_example_from_papers_to_export(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    matrix = (await client.post(f"{BASE}/example")).json()
    url = f"{BASE}/{matrix['id']}"
    assert matrix["papers"] == 3
    await world.work()
    await fill(world, client, url, "rules")
    rows = (await client.get(f"{url}/papers")).json()
    assert all(r["status"] == "ready" and r["fill_status"] == "done" and len(r["cells"]) == 4 for r in rows)
    export = await client.get(f"{url}/export.csv")
    found = {r["Paper"]: r for r in csv.DictReader(io.StringIO(export.text))}
    assert found["Desk naps and word recall in an invented firm"]["Sample"] == "84 office workers"
    assert "attachment" in export.headers["content-disposition"]
    assert "Not found by rules" in (await client.get(f"{url}/export.md")).text
    assert (await client.get(f"{url}/export.exe")).status_code == 422


async def test_a_two_column_pdf_keeps_its_quotes_and_the_file_is_deleted(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, paper, columns = await ready(world, client, two_column_pdf())
    world.model.answers = [answer(
        (1, "Randomised controlled trial", "This was a randomised controlled trial"),
        (2, "84 office workers", "We allocated 84 office workers to a 20-minute nap"),
        (3, "12% higher recall", "Word recall was 12% higher in the nap group than in the rest group"), (4, "", ""),
    )]
    await fill(world, client, url, "ai")
    read = (await client.get(paper)).json()
    assert [read["cells"][columns[c]]["status"] for c in columns] == ["verified"] * 3 + ["not_reported"]
    span = read["cells"][columns["Main result"]]
    assert read["text"][span["start"] : span["end"]].startswith("Word recall was 12%")
    async with world.services.database.transaction() as db:
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
    async with world.services.database.transaction(org) as db:
        row = await (await db.execute("SELECT count(upload) AS n FROM paper_comparison_matrix_papers")).fetchone()
    assert row["n"] == 0


async def read_as_text(content: bytes) -> Source:
    read = await ChildProcessPdfReader(MAX_PAGES, MAX_TEXT).read(content)
    return Source(from_pdf("a.pdf", read.pages, read.page_count, read.cut).text)


async def test_which_pdf_layouts_keep_their_sentences_and_table_rows() -> None:
    sentence = "Word recall was 12% higher in the nap group than in the rest group (95% CI 3% to 21%)."
    rows = [["Outcome", "Nap", "Rest"], ["Words recalled", "14.1", "12.6"], ["Alertness", "5.2", "5.1"]]
    cells = [[written(50 + 120 * x, 700 - 14 * y, [cell]) for x, cell in enumerate(row)] for y, row in enumerate(rows)]
    assert (await read_as_text(two_column_pdf())).find(sentence)
    by_row = await read_as_text(pdf(*(cell for row in cells for cell in row)))
    assert by_row.find("Words recalled 14.1 12.6")
    # Known limits: a file that stores its text in another order than people read it. The quote is not found then.
    across = [written(x, 740 - 12 * y, [line]) for y, pair in enumerate(zip(LEFT, RIGHT, strict=True))
              for x, line in zip((50, 320), pair, strict=True)]
    assert not (await read_as_text(pdf(*across))).find(sentence)
    by_column = await read_as_text(pdf(*(row[x] for x in range(3) for row in cells)))
    assert by_column.find("Words recalled") and not by_column.find("Words recalled 14.1 12.6")


async def test_files_that_cannot_be_read(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, _, _ = await ready(world, client)
    for name, content, code in (("a.docx", b"x", 422), ("a.txt", b"  ", 422), ("again.txt", TRIAL, 409)):
        assert (await send(client, url, name, content)).status_code == code, name
    for name, content in (("bad.pdf", b"%PDF-1.4 broken"), ("scan.pdf", blank_pdf()), ("latin.txt", b"caf\xe9")):
        assert (await send(client, url, name, content)).status_code == 202
        assert (await send(client, url, name, content)).status_code == 409
    await world.work()
    rows = (await client.get(f"{url}/papers")).json()
    assert [r["status"] for r in rows] == ["ready"] + ["failed"] * 3
    assert all(r["note"] for r in rows[1:]) and "OCR" in rows[2]["note"]
    assert (await send(client, url, "bad.pdf", b"%PDF-1.4 broken")).status_code == 202


async def test_people_are_never_overwritten(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, paper, columns = await ready(world, client)
    sample = {"revision": 0, "value": "84 staff", "quote": "84 office workers"}
    edited = (await client.put(f"{paper}/cells/{columns['Sample']}", json=sample)).json()
    assert edited["status"] == "verified" and edited["edited_by"] == "sam@example.com"
    await fill(world, client, url, "rules")
    method = (await client.get(paper)).json()["cells"][columns["Method"]]
    approval = {"revision": method["revision"], "approved": True}
    approved = (await client.put(f"{paper}/cells/{columns['Method']}/approval", json=approval)).json()
    assert approved["approved_by"] == "sam@example.com"
    world.model.answers = [answer((1, "12% higher", "Word recall was 12% higher in the nap group"), (2, "", ""))]
    await fill(world, client, url, "ai", again=True)
    cells = (await client.get(paper)).json()["cells"]
    assert cells[columns["Sample"]]["value"] == "84 staff" and cells[columns["Method"]]["origin"] == "rules"
    assert cells[columns["Main result"]]["status"] == "verified"
    assert cells[columns["Limitations"]]["status"] == "not_reported"
    change = {"revision": approved["revision"], "value": "Trial", "quote": ""}
    changed = (await client.put(f"{paper}/cells/{columns['Method']}", json=change)).json()
    assert changed["approved_by"] is None and changed["status"] == "unverified"


async def test_a_cell_approved_while_the_ai_reads_is_kept(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, paper, columns = await ready(world, client)
    await fill(world, client, url, "rules")
    before = (await client.get(paper)).json()["cells"][columns["Sample"]]
    original = world.model.structured

    async def approve_while_working(**call: Any) -> Any:
        body = {"revision": before["revision"], "approved": True}
        assert (await client.put(f"{paper}/cells/{columns['Sample']}/approval", json=body)).status_code == 200
        assert (await client.delete(f"{url}/columns/{columns['Method']}")).status_code == 200
        return await original(**call)

    world.model.answers = [answer((1, "A trial", "x"), (2, "Other", "y"), (3, "Better", "z"))]
    world.model.structured = approve_while_working  # type: ignore[method-assign]
    try:
        await fill(world, client, url, "ai")
    finally:
        del world.model.structured
    after = (await client.get(paper)).json()
    assert after["cells"][columns["Sample"]]["value"] == before["value"]
    assert after["cells"][columns["Main result"]]["value"] == "Better"
    assert columns["Method"] not in after["cells"] and "no answer for: Limitations" in after["fill_note"]


async def test_the_ai_is_only_paid_for_new_cells(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, paper, _ = await ready(world, client)
    world.model.answers = [answer(*((n, "", "") for n in range(1, 5)))]
    await fill(world, client, url, "ai")
    await fill(world, client, url, "ai")
    assert len(world.model.prompts) == 1
    columns = (await client.post(f"{url}/columns", json={"name": "Funding", "instruction": "Who paid"})).json()
    world.model.answers = [answer((1, "Nowhere", "University of Nowhere"))]
    await fill(world, client, url, "ai")
    assert "Funding" in world.model.prompts[1] and "Sample" not in world.model.prompts[1].split("<paper>")[0]
    cells = (await client.get(paper)).json()["cells"]
    assert cells[columns["columns"][-1]["id"]]["status"] == "verified"


async def test_without_ai_the_rows_say_why(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, paper, _ = await ready(world, client)
    for answers, reason in (([], "not switched on"), ([Unavailable("The AI service is busy.")], "busy")):
        world.model.answers = list(answers)
        assert (await client.post(f"{url}/fill", json={"method": "ai"})).json() == {"papers": 1}
        assert (await client.post(f"{url}/fill", json={"method": "ai"})).status_code == 409
        await world.work()
        read = (await client.get(paper)).json()
        assert read["fill_status"] == "failed" and reason in read["fill_note"] and read["cells"] == {}


async def test_two_people_cannot_overwrite_each_other(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    _, paper, columns = await ready(world, client)
    cell = f"{paper}/cells/{columns['Sample']}"
    for revision in (0, 1):
        edits = [client.put(cell, json={"revision": revision, "value": str(n), "quote": ""}) for n in range(3)]
        assert sorted(r.status_code for r in await asyncio.gather(*edits)) == [200, 409, 409]
    assert (await client.put(f"{cell}/approval", json={"revision": 1, "approved": True})).status_code == 409
    title = (await client.get(paper)).json()["title"]
    names = [client.put(paper, json={"before": title, "title": f"T{n}"}) for n in range(3)]
    assert sorted(r.status_code for r in await asyncio.gather(*names)) == [200, 409, 409]


async def test_invalid_input(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    assert (await client.post(BASE, json={"name": "  "})).status_code == 422
    url, paper, columns = await ready(world, client)
    body = {"revision": 0, "value": "x", "quote": ""}
    assert (await client.put(f"{paper}/cells/{uuid4()}", json=body)).status_code == 404
    empty = {"revision": 0, "approved": True}
    assert (await client.put(f"{paper}/cells/{columns['Sample']}/approval", json=empty)).status_code == 404
    assert (await client.put(f"{paper}/cells/{columns['Sample']}", json=body | {"value": "a\x00"})).status_code == 422
    assert (await client.post(f"{url}/fill", json={"method": "ai", "paper_id": str(uuid4())})).status_code == 404
    for n in range(17):
        response = await client.post(f"{url}/columns", json={"name": f"C{n}"})
    assert response.status_code == 422
    for column in columns.values():
        await client.delete(f"{url}/columns/{column}")
    assert (await client.post(f"{url}/fill", json={"method": "rules"})).status_code == 422


async def test_customers_cannot_reach_each_other(world: World) -> None:
    ann, bob = await world.sign_up("ann@example.com"), await world.sign_up("bob@example.com")
    url, paper, columns = await ready(world, ann)
    cell = f"{paper}/cells/{columns['Sample']}"
    edit = {"revision": 0, "value": "x", "quote": ""}
    attempts = [
        bob.get(url), bob.delete(url), bob.post(f"{url}/columns", json={"name": "x"}),
        bob.delete(f"{url}/columns/{columns['Sample']}"), bob.post(f"{url}/fill", json={"method": "rules"}),
        bob.get(f"{url}/export.csv"), send(bob, url, "a.txt", b"text"), bob.get(f"{url}/papers"), bob.get(paper),
        bob.put(paper, json={"before": "x", "title": "y"}), bob.delete(paper), bob.put(cell, json=edit),
        bob.put(f"{cell}/approval", json={"revision": 1, "approved": True}),
    ]
    assert [r.status_code for r in await asyncio.gather(*attempts)] == [404] * len(attempts)
    assert (await bob.get(BASE)).json() == []
    own, own_paper, own_columns = await ready(world, bob)
    mixed = [bob.get(f"{own}/papers/{paper.rsplit('/', 1)[1]}"),
             bob.put(f"{own_paper}/cells/{columns['Sample']}", json=edit),
             bob.put(f"{paper}/cells/{own_columns['Sample']}", json=edit)]
    assert [r.status_code for r in await asyncio.gather(*mixed)] == [404] * 3


async def test_the_database_itself_separates_customers(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, _, _ = await ready(world, client)
    await fill(world, client, url, "rules")
    async with world.services.database.transaction() as db:
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
        for table in TABLES:
            row = await (await db.execute(f"SELECT count(*) AS n FROM paper_comparison_matrix_{table}")).fetchone()
            assert row["n"] == 0, table
    async with world.services.database.transaction(org) as db:
        for table in TABLES:
            row = await (await db.execute(f"SELECT count(*) AS n FROM paper_comparison_matrix_{table}")).fetchone()
            assert row["n"] > 0, table
    assert (await client.delete(url)).status_code == 204 and (await client.get(url)).status_code == 404


async def test_paging_and_plan_limits(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    client = await world.sign_up("sam@example.com")
    monkeypatch.setitem(PLANS, "free", PLANS["free"].__class__(**{**vars(PLANS["free"]), "storage_items": 3}))
    made = await asyncio.gather(*(client.post(BASE, json={"name": "M"}) for _ in range(5)))
    assert sorted(r.status_code for r in made) == [201, 201, 201, 402, 402]
    first = (await client.get(f"{BASE}?limit=2")).json()
    assert len((await client.get(f"{BASE}?limit=2&before={first[-1]['id']}")).json()) == 1
    url = f"{BASE}/{first[0]['id']}"
    sent = await asyncio.gather(*(send(client, url, f"{n}.txt", b"Paper %d" % n) for n in range(5)))
    assert sorted(r.status_code for r in sent) == [202, 202, 202, 402, 402]
    page = (await client.get(f"{url}/papers?limit=2")).json()
    rest = (await client.get(f"{url}/papers?limit=2&after={page[-1]['id']}")).json()
    assert len({p["id"] for p in page + rest}) == 3 and len(rest) == 1


async def test_a_failing_job_is_reported_and_a_stale_one_changes_nothing(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url, paper, _ = await ready(world, client)
    world.model.answers = [RuntimeError("bug")] * MAX_ATTEMPTS
    await client.post(f"{url}/fill", json={"method": "ai"})
    for _ in range(MAX_ATTEMPTS):
        assert await world.worker.run_one()
        async with world.services.database.transaction() as db:
            await db.execute("UPDATE jobs SET run_at = now() WHERE failed_at IS NULL")
    failed = (await client.get(paper)).json()
    assert failed["fill_status"] == "failed" and "app failed" in failed["fill_note"]
    async with world.services.database.transaction() as db:
        await db.execute("UPDATE jobs SET failed_at = NULL, run_at = now(), attempts = 0")
    await world.work()
    assert (await client.get(paper)).json() == failed and len(world.model.prompts) == MAX_ATTEMPTS
