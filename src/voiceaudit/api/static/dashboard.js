"use strict";

// Read-only view of GET /report. Everything from the report (call ids,
// transcript excerpts, reasons) is untrusted, so it is only ever placed on the
// page through textContent, which cannot create markup.

const PAGE_SIZE = 50;
let flagged = [];
let filter = "ALL";
let shown = PAGE_SIZE;

const byId = (id) => document.getElementById(id);

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

const badge = (verdict) => el("span", verdict, "badge " + verdict);

// Calls that did not pass, plus records with no usable call_id. Worst first.
function flaggedFrom(report) {
  const calls = report.calls.filter((call) => call.verdict !== "PASS");
  const unidentified = report.unidentified.map((result) => ({
    call_id: null,
    verdict: result.verdict,
    conflict: false,
    versions: [result],
  }));
  const rank = (call) => (call.verdict === "VIOLATION" ? 0 : 1);
  return calls.concat(unidentified).sort((a, b) => rank(a) - rank(b));
}

function findingNode(finding) {
  const node = el("li");
  node.append(el("strong", finding.rule_id), el("span", ` (${finding.severity}, ${finding.effect})`));
  node.append(el("p", finding.message));
  node.append(el("p", "Evidence: " + finding.evidence.join(", "), "note"));
  for (const excerpt of finding.excerpts) {
    const quote = el("blockquote");
    quote.append(el("span", excerpt.ref, "ref"), el("span", excerpt.text, "excerpt"));
    node.append(quote);
  }
  return node;
}

function versionNode(version, index, total) {
  const node = el("div", undefined, "version");
  if (total > 1) {
    node.append(el("h3", `Version ${index + 1} of ${total}: ${version.content_hash.slice(0, 12)}`));
    node.append(badge(version.verdict));
  }
  if (version.findings.length) {
    const list = el("ul");
    list.append(...version.findings.map(findingNode));
    node.append(el("h4", "Rules with findings"), list);
  }
  if (version.review_reasons.length) {
    const list = el("ul");
    list.append(...version.review_reasons.map((reason) => el("li", reason)));
    node.append(el("h4", "Could not be fully checked"), list);
  }
  if (!version.findings.length && !version.review_reasons.length) {
    node.append(el("p", "No findings in this version."));
  }
  return node;
}

function callNode(call) {
  const details = el("details");
  const summary = el("summary");
  const name = call.call_id === null ? "(record without a usable call_id)" : call.call_id;
  summary.append(badge(call.verdict), el("span", name, "call-id"));
  if (call.conflict) summary.append(el("span", "conflicting versions", "badge conflict"));
  details.append(summary);
  details.append(...call.versions.map((v, i) => versionNode(v, i, call.versions.length)));
  const item = el("li");
  item.append(details);
  return item;
}

function renderCalls() {
  const matching = flagged.filter((call) => filter === "ALL" || call.verdict === filter);
  const visible = matching.slice(0, shown);
  byId("calls").replaceChildren(...visible.map(callNode));
  byId("showing").textContent = matching.length
    ? `Showing ${visible.length} of ${matching.length}`
    : "None.";
  byId("more").hidden = visible.length >= matching.length;
}

function renderCounts(report) {
  const s = report.summary;
  const counts = [
    ["Violation", s.verdicts.VIOLATION],
    ["Needs review", s.verdicts.NEEDS_REVIEW],
    ["Pass", s.verdicts.PASS],
    ["Calls", s.calls],
    ["Records without call_id", s.unidentified_records],
    ["Conflicts", s.conflicts],
    ["Records read", s.records_read],
    ["Exact duplicates", s.exact_duplicates],
  ];
  byId("counts").replaceChildren(
    ...counts.map(([label, value]) => {
      const box = el("div");
      box.append(el("dt", label), el("dd", value));
      return box;
    }),
  );
  byId("policy").textContent = `Policy ${report.policy.name}, version ${report.policy.version}`;
  const pending = byId("pending");
  pending.hidden = report.pending_records === 0;
  pending.textContent =
    `${report.pending_records} records are still waiting to be audited. ` +
    "Their calls are not counted or listed yet. Refresh later.";
}

async function load() {
  const status = byId("status");
  status.hidden = false;
  status.textContent = "Loading…";
  byId("refresh").disabled = true;
  try {
    const response = await fetch("/report", { cache: "no-store" });
    if (!response.ok) throw new Error(`the server answered ${response.status}`);
    const report = await response.json();
    flagged = flaggedFrom(report);
    shown = PAGE_SIZE;
    renderCounts(report);
    renderCalls();
    byId("results").hidden = false;
    status.hidden = true;
  } catch (error) {
    // Never leave old numbers on screen looking current.
    byId("results").hidden = true;
    status.textContent = `Could not load the report: ${error.message}`;
  } finally {
    byId("refresh").disabled = false;
  }
}

byId("refresh").addEventListener("click", load);
byId("more").addEventListener("click", () => {
  shown += PAGE_SIZE;
  renderCalls();
});
for (const button of byId("filters").children) {
  button.addEventListener("click", () => {
    filter = button.dataset.filter;
    shown = PAGE_SIZE;
    for (const other of byId("filters").children) {
      other.setAttribute("aria-pressed", String(other === button));
    }
    renderCalls();
  });
}
load();
