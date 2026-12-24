# Paper comparison matrix

Compare research papers in one table, with the passage behind every cell.

![A table with three invented papers. The cell with the main result is open, and its sentence is marked in the text of the paper](docs/images/main.png)

## What it does

For people who read many papers on one question, such as for a literature review. Each paper is a row and each question
a column. Every cell keeps the passage that it came from.

- Add papers as PDF, `.txt` or `.md`. The same file is not added twice.
- Four columns are there from the start: method, sample, main result, limitations. Add your own and remove others.
- Fill the first four with text rules, or any column with AI, or write a cell yourself.
- Open a cell to see its quote marked in the text of the paper. Correct it, save it, approve it.
- A cell whose quote is not in the paper is marked "Unverified", whoever wrote it.
- Export to CSV with quotes, authors and approvals, or to a Markdown table.

Cells that a person wrote or approved are never changed by the rules or the AI. If two people edit the same cell, the
second one is told and nothing is lost silently.

## How it works

```
PDF or text ──► plain text ──► text rules ──┐
   (the file is then deleted)               ├─► value + quote ──► code: is the quote in the paper?
                               AI ──────────┤                     are its numbers in the quote?
                               a person ────┘                          │
                                                       "Quote found" or "Unverified" ──► approval by a person
```

Reading and filling run in background jobs, one for each paper. PDFs are opened in a separate process with limits on
time and memory.

## Where AI is used, and how it is checked

Reading files, the text rules, the check of quotes and the exports need no AI.

"Fill with AI" sends the text of a paper with the names and descriptions of its open columns. The AI returns a short
value and one quote for each. Code then decides the status of the cell, never the AI:

- The quote must be in the paper as whole words. Case, spaces and the style of quotes and dashes do not matter.
- Every number of the value must be in the quote.
- An empty answer is shown as "Not reported".

This proves that the passage exists, not that it answers the question. "Quote found in paper" can stand next to a
sentence about somebody else's study. That is why a cell also has an approval by a person.

The text rules copy words that match patterns, in English only. For method and sample they prefer a sentence in which
the authors write about their own study. They still pick wrong sentences, so read them.

## How good it is

`uv run pytest tests/integration/test_paper_comparison_matrix.py -q -k pdf` makes small PDFs and reads them.
`uv run pytest tests/unit/test_paper_comparison_matrix.py -q` runs the rules on three short invented papers. They find
the right method and sample in all three. These papers were written for the tests, so this is no measure for real ones.

What happens to a PDF depends on the order in which its text is stored, which you cannot see on the page:

| Layout of the PDF | What works |
|---|---|
| One column | Sentences and table rows stay whole |
| Two columns, each stored from top to bottom | Sentences stay whole. Checked also with a two-column page printed by Chrome, with divided words and a table |
| Two columns, stored line by line across the page | **Does not work.** The lines of both columns are mixed |
| Table stored row by row | Each row stays in one line, but nothing says which column a number belongs to |
| Table stored column by column | **Does not work well.** All labels come first, then all numbers. Rows cannot be quoted |

When lines are mixed, a correct quote from the paper is marked "Unverified". But the text rules copy from the mixed
text, so they can show a mixed sentence as "Quote found in paper". Open the cell and look at the text of the paper: if
it reads wrong, add the paper as a `.txt` file instead.

All PDFs in these checks were generated. Papers from real publishers have not been measured. The answers of the live AI
have not been tried either; the tests use prepared answers.

## Try it with the API

Create a key on the account page.

```sh
curl $APP/api/v1/paper-comparison-matrix/matrices -H "Authorization: Bearer $KEY" \
  -H "Content-Type: application/json" -d '{"name": "Night work"}'
curl $APP/api/v1/paper-comparison-matrix/matrices/$ID/papers -H "Authorization: Bearer $KEY" -F file=@survey.txt
```

```json
{"id": "01a2a697-9ff7-7e7e-b3f5-9229a336ce27", "name": "Night work", "papers": 0, "columns": [{"name": "Method", …}, …], …}
{"id": "01a2a697-a015-7c31-af53-8bc5135840c1", "filename": "survey.txt", "status": "reading", "cells": {}, …}
```

Read the paper until its `status` is `ready`, fill the table, and export it when no `fill_status` is `working`:

```sh
curl $APP/api/v1/paper-comparison-matrix/matrices/$ID/fill -H "Authorization: Bearer $KEY" \
  -H "Content-Type: application/json" -d '{"method": "rules"}'
curl $APP/api/v1/paper-comparison-matrix/matrices/$ID/export.md -H "Authorization: Bearer $KEY"
```

```
{"papers":1}
| Paper | Method | Sample | Main result | Limitations |
| --- | --- | --- | --- | --- |
| Who naps before a night shift? A survey | cross-sectional survey | 412 nurses | A nap before the shift was reported by 41% of respondents … | Naps and lapses were self-reported, … |
```

## Limits

- **Size:** 5 MB for a file, the first 50 pages of a PDF and the first 200,000 characters of a paper. The row says when
  something was left out. A matrix holds 200 papers and 20 columns.
- **PDF:** see the table above. Scans without text are refused; run text recognition (OCR) first. Pictures and charts
  are not read. A quote that runs across a page break can contain the page header, and is then not found.
- **Titles:** taken from a line that starts with "Title:" or "#". A PDF gets its file name. You can rename a paper.
- **Languages:** the text rules know English only. The check of quotes works for every language.
- **Numbers:** the sign, the unit and the percent sign are not compared. "12" and "12%" count as the same.
- The AI gets one paper at a time. It does not compare papers with each other.

## Data and privacy

- **Stored:** the text of each paper, the cells with quotes, and the email address of whoever added a paper, or wrote or
  approved a cell. The uploaded file itself is deleted when its text has been read, or could not be read.
- **Who sees it:** every member of your organization, and programs with its API keys. Every member can edit and delete.
- **Sent to Anthropic:** nothing, unless you choose "Fill with AI" or "Read this paper again with AI". Then the full
  stored text of those papers is sent. Check that their licence allows it.
- **Deleting** a paper removes its text and cells, deleting a matrix removes all of its papers. Daily backups
  keep a copy for 14 days.


## Run it on your computer

Needs [uv](https://docs.astral.sh/uv/) and Docker or Podman.

```sh
uv sync
deploy/dev.sh up                                                        # database, Redis, migrations
uv run uvicorn --factory entrypoints.api:create --port 8000 --reload    # http://127.0.0.1:8000
uv run platform-worker                                                  # in a second terminal
```

Sign up on the page. Without a mail server, the link to confirm your address is printed in the worker's log.
Everything except the AI features works without a key. To switch them on, set `ANTHROPIC_API_KEY` for the worker.

## Put it online

```sh
deploy/setup.sh                 # asks for domain, email and AI settings; creates passwords
deploy/deploy.sh --monitoring   # builds, backs up, migrates and starts everything with HTTPS
```

One server with 2 CPUs and 4 GB memory is enough to start. [docs/OPERATIONS.md](docs/OPERATIONS.md) covers the first
deployment, updates and undoing them, backups and restore, and what to do when something is wrong.

## What it comes with

| Part | What it does |
|---|---|
| Accounts | Sign-up, email confirmation, password reset, teams with roles, API keys, history |
| Separate customers | Every query names the customer, and Postgres row-level security enforces it again |
| AI spending limits | Per customer and for the whole service, reserved before each call |
| Background jobs | A queue in Postgres, saved together with the change that needs it |
| Monitoring | Grafana dashboard, Prometheus, and warnings by email: errors, speed, jobs, AI cost, database, disk, backups |
| Backups | Every day, checked when they are made, with a tested restore script |
| Build | GitHub checks lint, types and all tests against real Postgres and Redis, then publishes the image |

## Code

```
src/
  products/paper_comparison_matrix/
    domain/             rules and calculations, without any framework
    application/        use cases, and the interfaces they need
    infrastructure/     Postgres and other outside systems
    api/  web/          HTTP routes, pages
  foundation/           accounts, limits, jobs, AI access, in the same layers
  entrypoints/          API server, worker, operator's commands
migrations/  deploy/  tests/  docs/
```

- [API](docs/API.md): every route. A running service describes each field at `/docs`.
- [Architecture](docs/ARCHITECTURE.md): how the parts work together, and why.

```sh
uv run ruff check . && uv run mypy && uv run pytest -q -n 4    # needs deploy/dev.sh up
```

## Not included

- Payments. Plans exist and are enforced; an operator sets them with `platform-admin set-plan`.
- Terms of service and a privacy policy. You need both before you take customers. Customers' texts are sent to
  Anthropic for the AI features, so name it as a processor of their data.
- Two-factor sign-in, single sign-on, and running on more than one server without changes to `compose.yaml`.

This repository is generated from a larger one that shares the foundation between products.
