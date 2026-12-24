import { $, action, api as call, busy, el, say, showUser } from "/static/common.js";

const ROOT = "/paper-comparison-matrix/matrices";
const api = (path, ...rest) => call(ROOT + path, ...rest);
const STATUS = { verified: "Quote found in paper", unverified: "Unverified", not_reported: "Not reported", not_found: "Not found by rules" };
const ORIGIN = { rules: "text rules", ai: "AI" };
const PAGE = 50, ROWS = 25, POLL_MS = 1500, MAX_FILE = 5_000_000;
let list = [], matrix = null, rows = [], more = false, open = null, timer = 0, changed = () => false;

const plural = (n, one) => `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`;
const para = (textContent, className = "") => el("p", { textContent, className });
const working = () => rows.some((r) => r.status === "reading" || r.fill_status === "working");

// Pages: "#" is the list, "#<matrix>" is one matrix.
async function route() {
  clearTimeout(timer); closeCell();
  const id = location.hash.slice(1);
  say("Loading…");
  try {
    if (id) { matrix = await api(`/${encodeURIComponent(id)}`); await loadRows(); } else { matrix = null; await loadList(); }
    say("");
  } catch (e) { matrix = null; say(e.message, true); }
  $("home").hidden = Boolean(matrix); $("matrix").hidden = $("nav").hidden = !matrix;
  if (matrix) { draw(); follow(); }
}
async function loadList(older = false) {
  const page = await api(`?limit=${PAGE}` + (older ? `&before=${list.at(-1).id}` : ""));
  list = older ? [...list, ...page] : page;
  $("older").hidden = page.length < PAGE;
  $("matrices").replaceChildren(...list.map((m) => el("li", {}, el("a", { href: `#${m.id}`, textContent: m.name }), el("span", { textContent: `${plural(m.papers, "paper")}, started by ${m.created_by}` }))));
  if (!list.length) $("matrices").append(el("li", { className: "soft", textContent: "No matrices yet." }));
}
async function loadRows(next = false) {
  // Reloading keeps every page that is on the screen.
  const wanted = next ? 1 : Math.max(1, Math.ceil(rows.length / ROWS)), id = matrix.id;
  const loaded = next ? [...rows] : [];
  let page = [];
  for (let i = 0; i < wanted; i++) {
    page = await api(`/${id}/papers?limit=${ROWS}` + (loaded.length ? `&after=${loaded.at(-1).id}` : ""));
    loaded.push(...page);
    if (page.length < ROWS) break;
  }
  if (matrix?.id !== id) return;
  rows = loaded; more = page.length === ROWS;
}
// Reading and filling happen in the background, so look again until they are done.
function follow() {
  clearTimeout(timer);
  if (!matrix || !working()) return;
  const id = matrix.id;
  timer = setTimeout(async () => {
    try { await loadRows(); if (matrix?.id === id) draw(); } catch (e) { say(e.message, true); }
    follow();
  }, POLL_MS);
}

function draw() {
  const focus = nameOf(document.activeElement?.closest?.("#table button, #table a, #table input, #table summary"));
  const kept = document.querySelector("#table details[open] form"), scroll = document.querySelector(".scroll")?.scrollLeft ?? 0;
  const files = el("input", { type: "file", multiple: true, accept: ".pdf,.txt,.md" });
  files.onchange = () => busy(files, "Adding papers…", () => upload([...files.files]));
  const waiting = working(), none = !rows.some((r) => r.status === "ready");
  const ai = action("Fill with AI", (e) => { if (confirm("This sends the text of your papers to Anthropic. Check that their licence allows it. Continue?")) fill(e.target, { method: "ai" }); }, "main");
  const rules = action("Fill with text rules", (e) => fill(e.target, { method: "rules" }));
  ai.disabled = rules.disabled = waiting || none;
  const link = (kind, text) => el("a", { className: "button", href: `/api/v1${ROOT}/${matrix.id}/export.${kind}`, textContent: text });
  const parts = [el("h1", { textContent: matrix.name }),
    el("div", { className: "row" }, el("label", { className: "file" }, "Add papers", files), ai, rules, link("csv", "CSV"), link("md", "Markdown")),
    el("small", { textContent: "PDF, .txt or .md, up to 5 MB each. Text rules copy the words that match a pattern, so read them before you approve. The AI fills cells that are empty or were filled by rules; cells that people wrote or approved never change." }),
    waiting && para("Working on the papers…", "note"),
    rows.length ? table() : para("No papers yet. Add some above."),
    more && action("Show more papers", (e) => busy(e.target, "Loading…", async () => { await loadRows(true); draw(); follow(); }), "link"),
    kept ? kept.parentElement : el("details", {}, el("summary", { textContent: "Add a column" }), columnForm()),
    el("div", { className: "row" }, action("Delete matrix", (e) => {
      if (confirm(`Delete “${matrix.name}” with its papers and cells? This cannot be undone.`)) busy(e.target, "Deleting…", async () => { await api(`/${matrix.id}`, "DELETE"); location.hash = ""; });
    }))];
  $("table").replaceChildren(...parts.filter(Boolean));
  if (document.querySelector(".scroll")) document.querySelector(".scroll").scrollLeft = scroll;
  // The table is drawn again while papers are read. The keyboard focus stays where it was.
  if (focus && document.activeElement === document.body) [...document.querySelectorAll("#table button, #table a, #table input, #table summary")].find((n) => nameOf(n) === focus)?.focus({ preventScroll: true });
}
const nameOf = (node) => node && (node.ariaLabel || node.textContent || node.type);
async function upload(chosen) {
  const problems = [];
  for (const [i, file] of chosen.entries()) {
    say(`Adding ${i + 1} of ${chosen.length}: ${file.name}`);
    if (file.size > MAX_FILE) { problems.push(`${file.name} is over 5 MB.`); continue; }
    const body = new FormData(); body.append("file", file);
    try { await api(`/${matrix.id}/papers`, "POST", body); } catch (e) { problems.push(e.message); }
  }
  await loadRows(); draw(); follow();
  if (problems.length) throw new Error(problems.join(" "));
}
const fill = (button, body) => busy(button, "Starting…", async () => { await api(`/${matrix.id}/fill`, "POST", body); await loadRows(); draw(); follow(); });
function columnForm() {
  const form = el("form", { className: "stack" }, el("label", {}, "Name", el("input", { name: "name", required: true, maxLength: 200, placeholder: "Funding" })),
    el("label", {}, "What to look for", el("input", { name: "instruction", maxLength: 1000, placeholder: "Who paid for the study" })), el("button", { textContent: "Add column" }));
  form.onsubmit = (event) => {
    event.preventDefault();
    busy(event.submitter, "Adding…", async () => { matrix = await api(`/${matrix.id}/columns`, "POST", Object.fromEntries(new FormData(form))); form.parentElement.open = false; draw(); return "Column added. Fill it with AI or by hand."; });
  };
  return form;
}
function table() {
  const head = matrix.columns.map((c) => el("th", { scope: "col", title: c.instruction }, c.name, " ", action("Remove", (e) => {
    if (confirm(`Remove the column “${c.name}” and its cells?`)) busy(e.target, "Removing…", async () => { matrix = await api(`/${matrix.id}/columns/${c.id}`, "DELETE"); if (open?.column === c.id) closeCell(); await loadRows(); draw(); });
  }, "link")));
  return el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, el("th", { scope: "col", textContent: "Paper" }), ...head)), el("tbody", {}, ...rows.map(row))));
}
function row(p) {
  const state = p.status === "reading" ? "Reading the file…" : p.fill_status === "working" ? "Filling the row…" : "";
  const tools = el("div", { className: "row" }, p.status === "ready" && action("Rename", (e) => {
    const title = prompt("Title of the paper", p.title)?.trim();
    if (title && title !== p.title) busy(e.target, "Saving…", async () => { await api(`/${matrix.id}/papers/${p.id}`, "PUT", { before: p.title, title }); await loadRows(); draw(); });
  }, "link"), action("Remove", (e) => {
    if (confirm(`Remove “${p.title}” and its cells?`)) busy(e.target, "Removing…", async () => { await api(`/${matrix.id}/papers/${p.id}`, "DELETE"); if (open?.paper === p.id) closeCell(); await loadRows(); draw(); });
  }, "link"));
  for (const b of tools.children) b.ariaLabel = `${b.textContent} ${p.title}`;
  const first = el("th", { scope: "row" }, p.title, state && el("small", { textContent: state }), p.note && el("small", { className: p.status === "failed" ? "tag unverified" : "", textContent: p.note }),
    p.fill_note && el("small", { className: "tag unverified", textContent: p.fill_status === "failed" ? `Not filled: ${p.fill_note}` : p.fill_note }), tools);
  return el("tr", {}, first, ...matrix.columns.map((c) => el("td", {}, p.status === "ready" && cellButton(p, c))));
}
function cellButton(p, c) {
  const cell = p.cells[c.id], b = action("", () => leave() && showCell(p.id, c.id), "value");
  b.dataset.cell = p.id + c.id;
  b.setAttribute("aria-pressed", String(open?.paper === p.id && open?.column === c.id));
  b.append(cell?.value || (cell ? "" : "Empty"), cell && cell.status !== "verified" ? el("small", { className: `tag ${cell.status}`, textContent: STATUS[cell.status] }) : "", cell?.approved_by ? el("small", { className: "tag approved", textContent: "Approved" }) : "");
  b.setAttribute("aria-label", `${c.name}, ${p.title}: ${cell?.value || (cell ? STATUS[cell.status] : "empty")}. Open the evidence`);
  return b;
}

// One cell with its evidence
const leave = () => !open || !changed() || confirm("You changed this cell and did not save it. Leave it anyway?");
function closeCell() { open = null; changed = () => false; $("cell").hidden = true; $("matrix").classList.remove("split"); }
async function showCell(paperId, columnId, done = "") {
  say("Loading…");
  try {
    const paper = await api(`/${matrix.id}/papers/${paperId}`), column = matrix.columns.find((c) => c.id === columnId);
    open = { paper: paperId, column: columnId };
    rows = rows.map((r) => (r.id === paperId ? { ...r, ...paper } : r));
    draw(); renderCell(paper, column); say(done);
  } catch (e) { say(e.message, true); }
}
function renderCell(paper, column) {
  const cell = paper.cells[column.id], revision = cell?.revision ?? 0, path = `/${matrix.id}/papers/${paper.id}/cells/${column.id}`;
  const value = el("textarea", { rows: 3, maxLength: 1000, value: cell?.value ?? "" }), quote = el("textarea", { rows: 4, maxLength: 2000, value: cell?.quote ?? "" });
  changed = () => value.value !== (cell?.value ?? "") || quote.value !== (cell?.quote ?? "");
  // Positions count whole characters, so index an array and not the UTF-16 string.
  const letters = Array.from(paper.text), found = cell && cell.start !== null;
  const source = el("div", { className: "source", tabIndex: 0, ariaLabel: "Text of the paper" }, ...(found ? [letters.slice(0, cell.start).join(""), el("mark", { textContent: letters.slice(cell.start, cell.end).join("") }), letters.slice(cell.end).join("")] : [paper.text]));
  const put = (button, end, body, done) => busy(button, "Saving…", async () => { await api(path + end, "PUT", { revision, ...body }); await showCell(paper.id, column.id, done); return done; });
  const by = cell && (cell.edited_by ?? ORIGIN[cell.origin]);
  const copy = action("Use the selected text as the quote", () => { const text = String(getSelection()).trim(); if (text) quote.value = text.slice(0, 2000); else say("Select a passage in the paper first.", true); });
  $("cell").replaceChildren(el("div", { className: "row" }, el("h2", { textContent: column.name }), action("Close", () => { if (leave()) shut(paper, column); })), para(paper.title, "soft"),
    ...(cell ? [para(`${STATUS[cell.status]}. ${cell.note}`, `tag ${cell.status}`), para(`Filled by ${by}.${cell.approved_by ? ` Approved by ${cell.approved_by}.` : ""}`, "tag")] : [para("This cell is empty.", "tag")]),
    el("label", {}, "Text of the cell", value), el("label", {}, "Supporting quote, copied from the paper", quote),
    el("div", { className: "row" }, action("Save and check", (e) => put(e.target, "", { value: value.value, quote: quote.value }, "Cell saved and checked."), "main"),
      ...(cell ? [action(cell.approved_by ? "Take approval back" : "Approve", (e) => {
        if (changed()) return say("Save your changes before you approve.", true);
        put(e.target, "/approval", { approved: !cell.approved_by }, cell.approved_by ? "Approval taken back." : "Approved.");
      })] : [])),
    el("h3", { textContent: "The paper" }), source, el("div", { className: "row" }, copy),
    el("div", { className: "row" }, action("Read this paper again with AI", (e) => { if (confirm("This sends the paper to Anthropic, and replaces the AI's cells in this row that nobody approved. Continue?")) { closeCell(); fill(e.target, { method: "ai", paper_id: paper.id, again: true }); } }, "link")));
  $("cell").hidden = false; $("matrix").classList.add("split");
  $("cell").focus({ preventScroll: innerWidth > 1000 });
  const mark = source.querySelector("mark");
  if (mark) source.scrollTop = Math.max(0, mark.offsetTop - 80);
  if (innerWidth <= 1000) $("cell").scrollIntoView();
}
function shut(paper, column) {
  closeCell(); draw();
  [...document.querySelectorAll(".value")].find((b) => b.dataset.cell === paper.id + column.id)?.focus();
}
addEventListener("keydown", (event) => { if (event.key === "Escape" && open && !event.target.matches?.("textarea") && leave()) shut({ id: open.paper }, { id: open.column }); });

$("make").onsubmit = (event) => {
  event.preventDefault();
  busy(event.submitter, "Creating…", async () => { const m = await api("", "POST", { name: $("name").value }); event.target.reset(); location.hash = m.id; });
};
$("example").onclick = (e) => busy(e.target, "Adding the example…", async () => { location.hash = (await api("/example", "POST")).id; });
$("older").onclick = (e) => busy(e.target, "Loading…", () => loadList(true));
addEventListener("hashchange", () => { rows = []; route(); });
say("Loading…");
showUser().then(route).catch((e) => say(e.message, true));
