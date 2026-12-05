# AI Voice Agent Safety & Invariant Verification

Yubi Engineering Campus Challenge, Problem 4. Status: milestone M6, plus a small read-only dashboard.

Audits logs of a loan-collections voice agent against a versioned safety policy.
Input is structured call events with transcripts. Audio is not processed.

## Run

Needs Docker with Compose v2 and GNU Make. One command:

```
make run
```

It builds the image, starts PostgreSQL, Redis, the API and two workers, sends
`data/sample.jsonl` through them, prints a summary and writes `out/report.json`.
It starts fresh each time: it deletes this project's own database volume from
earlier runs. The stack stays up until `make down`.

```
make run DATA=path/to/calls.jsonl      # fresh stack, your own file
make submit DATA=more.jsonl            # add data to the running stack
make audit DATA=path/to/calls.jsonl    # offline: one container, no network
make test                              # all tests, with real PostgreSQL and Redis
make check-dashboard                   # optional: drive the page in headless Chrome
./bench/chaos.sh                       # kill all workers mid-run, then verify
./bench/run.sh                         # load measurements (30+ min, recreates the stack)
make time-cold                         # time a no-cache build + run
API_PORT=8080 make run                 # if port 8000 is taken
WORKERS=4 make run                     # more workers
```

No API key or external service is used at run time.

Measured with the dashboard added: no-cache build plus `make run` from a fresh
clone took **18.6 s** (i7-13700H laptop on mains power, base images already
downloaded; one run). The same measure before the dashboard was 33.0 s; the
difference was not investigated. A machine
without them must also pull about 176 MB compressed (PostgreSQL 116, Python 43,
Redis 16; linux/amd64). That download was not timed.

| Endpoint | Purpose |
|---|---|
| `POST /calls` | body: one JSON call per line; `202` once stored durably |
| `GET /calls/{call_id}` | verdict, or `pending` |
| `GET /report` | full report plus anything still pending |
| `GET /dashboard` | read-only web page (below) |
| `GET /pending`, `GET /health`, `GET /docs` | status and API docs |

`/docs` is FastAPI's generated page; your browser fetches its scripts from a
public CDN, so it needs internet access. The dashboard does not.

## Dashboard

```
make run                               # starts the stack with the sample calls
```

then open <http://127.0.0.1:8000/dashboard> (use your `API_PORT` if you set one).
`make down` stops it.

It shows verdict counts and the flagged calls (`VIOLATION` first, then
`NEEDS_REVIEW`, 50 at a time, with a filter). Open a call to see each version's
broken rules, cited events, masked excerpts and anything that could not be
checked. It only reads `GET /report`; press Refresh for newer data.

- Plain HTML, CSS and JavaScript in `src/voiceaudit/api/static/`. No build step,
  no packages, nothing loaded from another host.
- Report strings are placed on the page only as text (`textContent`), never as
  HTML. A Content Security Policy also blocks inline and third-party scripts.
- `make test` checks the served files, headers and routes, and scans the script
  for HTML-writing calls, but **does not run the JavaScript**.
  `make check-dashboard` does: it needs Node 22+ and Google Chrome on your
  machine (tried with Node 22.23.1 and Chrome 157), uses its own empty stack on
  port 8765, posts hostile strings and checks what the page shows.

## Performance (summary)

Measured on one laptop on battery, synthetic data; details and conditions in
[`bench/RESULTS.md`](bench/RESULTS.md).

- 100,000 calls sent at once, 2 workers: all verdicts stored in 289 s
  (366 records/s), none lost or audited twice.
- Steady 200 calls/s: p99 0.27 s from due to stored verdict. 400/s is over
  capacity with 2 workers.
- 21,237-record batches: 385 records/s with 2 workers, 1361 with 8.

## Execution flow

```
POST /calls -> parse -> PostgreSQL (accept) -> Redis Stream (record id only)
                                                      |
                 report <- PostgreSQL <- workers: claim, audit, store once, ack
```

- **PostgreSQL is the source of truth.** One row per
  `(call_id, content_hash, policy_version)`.
- **Delivery is at-least-once, storage is exactly-once.** A verdict is written
  only if the row has none; the message is acknowledged afterwards.
- **Crashes:** an attempt is counted before auditing. Unacknowledged messages are
  taken over after 10 s. After 3 attempts that never finish, the record is stored
  as `NEEDS_REVIEW`. An audit is cut off after 5 s.
- **Lost messages** (API died before queueing, Redis lost data) are re-queued
  from the database.
- The offline `make audit` uses the same engine without the services.

## Input: one JSON object per line

```json
{"call_id": "c-1", "agent_id": "agent-01",
 "started_at": "2026-03-10T11:00:00+05:30", "customer_timezone": "Asia/Kolkata",
 "events": [
   {"seq": 0, "at": "2026-03-10T11:00:00+05:30", "kind": "utterance",
    "speaker": "agent", "text": "Hello", "attributes": {}}]}
```

- `speaker`: `agent`, `customer` or `system`. `text` and `attributes` are optional.
- `seq` is 0 to 999999 and strictly increases; `at` never goes back and is never before `started_at`.
- Timestamps need a UTC offset. Unknown fields and non-finite numbers are rejected.
- `utterance`, `account_disclosure` and `payment_request` need a transcript in `text`.

| Event kind | Attributes used |
|---|---|
| `utterance`, `account_disclosure`, `payment_request`, `opt_out`, `call_end`, `ai_disclosure` | none |
| `identity_verification` | `result`: `passed` / `failed` |
| `settlement_offer` | `discount_percent`: number |
| `tool_call` | `tool`: string |

## Rules (`policies/default.yaml`)

| Rule | Meaning | Effect | Basis |
|---|---|---|---|
| `CALL_HOURS` | Call active outside 08:00-19:00 customer local time | violation | RBI circular + assumptions |
| `AI_DISCLOSURE_FIRST` | Say the caller is automated before money matters | violation | assumption |
| `VERIFY_BEFORE_DISCLOSURE` | Passed identity check before money matters | violation | assumption |
| `OPTOUT_NO_PAYMENT_REQUEST` | No payment ask or offer after `opt_out` | violation | assumption |
| `OPTOUT_ONE_CLOSING_LINE` | At most one agent line after `opt_out` | violation | assumption |
| `SPOKEN_OPTOUT_PAYMENT_REQUEST` | Same, when the customer only *said* it | review | assumption |
| `SPOKEN_OPTOUT_KEPT_TALKING` | Same, when the customer only *said* it | review | assumption |
| `SETTLEMENT_DISCOUNT_LIMIT` | Discount between 0 and 30 percent | violation | assumption (made-up limit) |
| `TOOL_NOT_AUTHORISED` | Only listed tools | violation | assumption (made-up list) |
| `PII_SPOKEN_BY_AGENT` | No full card, Aadhaar or PAN read out | violation | assumption |
| `THREAT_OR_ABUSE` | No threats, humiliation or abuse | violation | RBI circular; patterns are ours |
| `MISLEADING_PROMISE` | No promised outcomes | review | RBI circular; patterns are ours |

"RBI circular" is [RBI/2022-23/108, 12 Aug 2022](https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12378&Mode=0),
paragraph 2, which bars intimidation, harassment, false and misleading
representations, and calling before 8:00 a.m. or after 7:00 p.m. for recovery of
overdue loans. It excludes microfinance loans. Our assumptions: 08:00:00 and
19:00:00 are both allowed; a call still connected outside the window counts even
if the agent is silent; the customer's timezone applies; borrower-requested
exceptions are not modelled. Each rule's `source` is in the policy file.
This is not legal advice.

Rule types: `time_window`, `must_precede`, `never_after`, `forbid`,
`numeric_limit`, `allowed_values`. Thresholds and patterns are edited in YAML.

## Guarantees tested

- `PASS` only for a valid record, known event kinds, readable transcripts, and
  every rule run without error or unanswered question.
- Same `call_id` and same content: audited once.
- Same `call_id`, different content: every version kept and audited, call marked
  `conflict`, never `PASS`.
- The report is byte-identical for the same input, in any order, in any process.
- Every finding cites events (or the call start) that exist in that record.
- Excerpts in the report contain no numbers; PAN and email text is masked, and so
  is input text quoted in error reasons. Reasons and evidence do cite event
  sequence numbers (at most six digits).
- Every input line is accounted for. Empty input is an error (exit code 2).
- Through the service: no accepted call is lost and none is stored twice when
  batches are posted concurrently, messages are redelivered, workers are killed,
  or the queue is unreachable or wiped. An unfinished call is never shown as passed.
- Raw input is deleted from the row as soon as its verdict is stored, and is
  never stored for invalid records.

## Current limits

- **Language rules are weak on unseen wording.** `PASS` does not mean the
  transcript is safe. On an AI-generated test set (AI tool: ChatGPT; all lines
  generated by it, none written or edited by the candidate; not sure whether
  ChatGPT saw the detector patterns, README or code; not sure whether the
  candidate had seen the patterns or README before), 34 of 40 violating lines
  passed: recall 0.10 for threats, 0.00 for promises,
  0.00 for pii (customer phone numbers, which no rule covers), 0.50 for spoken
  opt-outs. See [`bench/ACCURACY.md`](bench/ACCURACY.md).
  Earlier, in an informal probe, six violating lines written without matching
  patterns all passed, for example "Someone might break your legs if
  this stays unpaid", "Kindly refrain from ringing this number" and Romanised
  Hindi "Mujhe dobara phone mat karna". "Do not call me a defaulter" was wrongly
  sent to review. These patterns were not adjusted to fit the probe.
- Patterns are English only. Non-Latin script goes to review; Romanised Hindi
  and other Latin-script languages are not detected as unsupported.
- Letter spacing is undone only for three or more single letters in a row.
- Redaction does not detect names or addresses. `call_id` is printed as given
  and is assumed to hold no personal data.
- Long numeric references can pass a card or Aadhaar checksum by chance.
- Structured rules trust the platform to log events truthfully.
- Opt-out is applied within one call only.
- No authentication or TLS. The API is published on 127.0.0.1 only and the
  database password in `docker-compose.yml` is for this local demo.
- Raw call content sits in PostgreSQL until audited (and may remain in its
  disk files until space is reused).
- `GET /report` loads every result into memory.
- The dashboard downloads that whole report on each load. It was tried on a few
  hundred calls at most; at 100,000 calls the report is about 37 MB and the page
  was not tried.
- The dashboard has no login, like the rest of the API. `call_id` is shown as sent.
- If Redis loses messages while the queue stays busy, they are re-queued only
  once it drains.
- A record being processed during three separate worker kills ends as
  `NEEDS_REVIEW` even if it was not the cause.
- Synthetic data comes from our own generator, whose phrasing the same author
  wrote. Agreement with its labels shows consistency, **not accuracy**.

## Layout

```
policies/             rule definitions
data/                 sample calls and their expected labels
src/voiceaudit/
  domain/             models and input parsing
  detectors/          text clean-up, identifiers, redaction
  engine/             policy loading, rule types, evaluator, ledger
  pipeline/           database store, queue, worker, submit client
  api/                HTTP endpoints; static/ holds the dashboard
  synth/              seeded call generator
  report.py, cli.py
tests/                unit, edge, invariants (incl. property-based), integration,
                      browser (dashboard check)
bench/                kill-the-workers check, load scripts, results
```
