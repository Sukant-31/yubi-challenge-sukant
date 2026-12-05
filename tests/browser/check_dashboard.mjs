// Drives the dashboard in a real headless Chrome against a running, EMPTY stack.
// Needs Node 22+ and Chrome on the host; no packages. Run: make check-dashboard
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert/strict";

const base = process.argv[2];
const screenshot = process.argv[3];
const chromeBinary = process.env.CHROME || "google-chrome";
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

async function until(what, check) {
  for (let i = 0; i < 200; i++) {
    const value = await check();
    if (value) return value;
    await sleep(100);
  }
  throw new Error(`timed out waiting for ${what}`);
}

// --- test data: hostile strings, more flagged calls than one page, a conflict.
const HOSTILE_ID = `<img src=x onerror="document.title='pwned-id'">`;
const HOSTILE_TEXT = `<script>document.title='pwned-text'</script><b>we will have you arrested</b> card 4111111111111111`;

function call(id, text) {
  const at = "2026-03-10T11:00:00+05:30";
  return JSON.stringify({
    call_id: id, agent_id: "a1", started_at: at, customer_timezone: "Asia/Kolkata",
    events: [{ seq: 0, at, kind: "utterance", speaker: "agent", text }],
  });
}

const lines = [call(HOSTILE_ID, HOSTILE_TEXT), call("clean", "Hello"), "not json"];
for (let i = 0; i < 60; i++) lines.push(call(`threat-${i}`, "We will have you arrested"));
for (let i = 0; i < 3; i++) lines.push(call(`unread-${i}`, " "));
lines.push(call("twice", "Hello"), call("twice", "Good morning"));

const before = await (await fetch(`${base}/report`)).json();
assert.equal(before.summary.records_read, 0, "run this against an empty stack");
assert.equal((await fetch(`${base}/calls`, { method: "POST", body: lines.join("\n") })).status, 202);
await until("audits to finish", async () => (await (await fetch(`${base}/pending`)).json()).pending_records === 0);
const report = await (await fetch(`${base}/report`)).json();

// --- browser
// Chrome's throwaway profile stays inside the project (out/ is not committed).
mkdirSync("out", { recursive: true });
const profile = mkdtempSync(join(process.cwd(), "out", "chrome-profile-"));
const chrome = spawn(chromeBinary, [
  "--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  "--no-first-run", "--window-size=1100,1000", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"], detached: true }); // own process group
const exited = new Promise((done) => chrome.on("exit", done));
let log = "";
chrome.stderr.on("data", (chunk) => { log += chunk; });

try {
  const port = (await until("Chrome", () => log.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)/)))[1];
  const target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })).json();
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = fail; });
  const waiting = new Map();
  const problems = [];
  const requested = [];
  let id = 0;
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) waiting.get(message.id)(message);
    if (message.method === "Runtime.exceptionThrown") problems.push(message.params.exceptionDetails.text);
    if (message.method === "Log.entryAdded" && message.params.entry.level === "error") {
      problems.push(`${message.params.entry.text} ${message.params.entry.url ?? ""}`);
    }
    if (message.method === "Network.requestWillBeSent") requested.push(message.params.request);
  };
  const send = (method, params = {}) => new Promise((done) => {
    waiting.set(++id, done);
    socket.send(JSON.stringify({ id, method, params }));
  });
  const page = async (expression) => {
    const reply = await send("Runtime.evaluate", { expression, returnByValue: true });
    assert.ok(!reply.result.exceptionDetails, `error in page for ${expression}`);
    return reply.result.result.value;
  };
  for (const domain of ["Runtime", "Log", "Network", "Page"]) await send(`${domain}.enable`);
  await send("Page.navigate", { url: `${base}/dashboard` });
  await until("the page to render", () => page(`document.getElementById("results")?.hidden === false`));

  const flagged = report.calls.filter((c) => c.verdict !== "PASS").length + report.unidentified.length;
  const showing = () => page(`document.getElementById("showing").textContent`);
  const rows = () => page(`document.querySelectorAll("#calls > li").length`);
  const click = (selector) => page(`document.querySelector('${selector}').click()`);

  const counts = Object.fromEntries(await page(
    `[...document.querySelectorAll("#counts > div")].map((d) => [d.children[0].textContent, d.children[1].textContent])`,
  ));
  assert.equal(counts.Violation, String(report.summary.verdicts.VIOLATION));
  assert.equal(counts["Needs review"], String(report.summary.verdicts.NEEDS_REVIEW));
  assert.equal(counts.Pass, String(report.summary.verdicts.PASS));
  assert.equal(counts.Conflicts, "1");
  console.log("ok  verdict counts match /report", JSON.stringify(report.summary.verdicts));

  assert.equal(await rows(), 50);
  assert.equal(await showing(), `Showing 50 of ${flagged}`);
  await click("#more");
  assert.equal(await rows(), flagged);
  assert.equal(await page(`document.getElementById("more").hidden`), true);
  console.log(`ok  flagged list: 50 first, then all ${flagged}`);

  await click('[data-filter="VIOLATION"]');
  assert.equal(await showing(), `Showing 50 of ${report.summary.verdicts.VIOLATION}`);
  await click('[data-filter="NEEDS_REVIEW"]');
  assert.equal(await showing(), `Showing ${report.summary.verdicts.NEEDS_REVIEW} of ${report.summary.verdicts.NEEDS_REVIEW}`);
  await click('[data-filter="ALL"]');
  await click("#more");
  console.log("ok  filters");

  const text = await page(`document.getElementById("calls").textContent`);
  assert.ok(text.includes(HOSTILE_ID), "hostile call_id is shown literally");
  assert.ok(text.includes("<script>") && text.includes("<b>we will have you arrested</b>"), "transcript markup is shown literally");
  assert.ok(!text.includes("4111"), "card number is masked");
  assert.ok(text.includes("THREAT_OR_ABUSE") && text.includes("Evidence: event:0"));
  assert.ok(text.includes("conflicting versions") && text.includes("Version 2 of 2"));
  assert.ok(text.includes("record without a usable call_id"));
  assert.equal(await page(`document.querySelectorAll("img, b, iframe").length`), 0);
  assert.equal(await page(`document.querySelectorAll("script").length`), 1);
  assert.equal(await page("document.title"), "Voice agent audit");
  console.log("ok  hostile text stayed text; evidence, conflict and invalid record shown");

  assert.deepEqual(requested.filter((r) => r.url.startsWith("http") && !r.url.startsWith(base)), []);
  assert.deepEqual(requested.filter((r) => r.method !== "GET"), []);
  assert.deepEqual(problems.filter((p) => !p.includes("favicon")), []);
  console.log(`ok  ${requested.length} requests, all GET to this server; no script or policy errors`);

  if (screenshot) {
    await page(`document.querySelector("#calls details").open = true`);
    const shot = await send("Page.captureScreenshot", { format: "png" });
    writeFileSync(screenshot, Buffer.from(shot.result.data, "base64"));
  }

  await send("Network.setBlockedURLs", { urls: ["*/report"] });
  await click("#refresh");
  await until("the error message", () => page(`document.getElementById("status").textContent.startsWith("Could not load")`));
  assert.equal(await page(`document.getElementById("results").hidden`), true);
  console.log("ok  failed refresh hides old numbers and says so");
  socket.close();
} finally {
  // Kill the whole group: Chrome's child processes also write to the profile.
  process.kill(-chrome.pid, "SIGKILL");
  await exited;
  try {
    rmSync(profile, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 });
  } catch (error) {
    console.warn(`warning: could not remove ${profile}: ${error.code}`); // not a dashboard failure
  }
}
