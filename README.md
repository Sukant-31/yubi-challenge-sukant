# AI Voice Agent Safety & Invariant Verification

Yubi Engineering Campus Challenge, Problem 4. Status: milestone M2.

Audits logs of a loan-collections voice agent against a versioned safety policy.
Input is structured call events with transcripts. Audio is not processed.

## Run

Needs Docker and GNU Make. One command builds the image and audits the sample:

```
make run
```

The summary prints to the terminal; the full report is written to `out/report.json`.

```
make run DATA=path/to/calls.jsonl    # audit your own file
make test                            # run the test suite in a container
make time-cold                       # time a no-cache build + run
```

The container runs with `--network none`. No API key or external service is used.

Measured at M1: no-cache build plus sample run from a fresh clone took **7.3 s**
(i7-13700H laptop, base image already downloaded). A machine without the base
image must also pull it (about 43 MB compressed for linux/amd64).

## Execution flow

```
JSONL line -> parse_record -> audit_record (policy rules) -> Ledger -> report
              never raises     PASS / NEEDS_REVIEW /          dedupe and
                               VIOLATION                      conflicts
```

## Input: one JSON object per line

```json
{"call_id": "c-1", "agent_id": "agent-01",
 "started_at": "2026-03-10T11:00:00+05:30", "customer_timezone": "Asia/Kolkata",
 "events": [
   {"seq": 0, "at": "2026-03-10T11:00:00+05:30", "kind": "utterance",
    "speaker": "agent", "text": "Hello", "attributes": {}}]}
```

- `speaker`: `agent`, `customer` or `system`. `text` and `attributes` are optional.
- `seq` strictly increases; `at` never goes back and is never before `started_at`.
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
- Excerpts and error reasons in the report contain no numbers; card, Aadhaar,
  PAN and email text is masked.
- Every input line is accounted for. Empty input is an error (exit code 2).

## Current limits

- **Language rules are weak on unseen wording.** `PASS` does not mean the
  transcript is safe. In an informal probe, six violating lines written without
  matching patterns all passed, for example "Someone might break your legs if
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
- In-memory, single process. No API, queue or database yet.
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
  synth/              seeded call generator
  report.py, cli.py
tests/                unit, edge, invariants (incl. property-based), integration
```
