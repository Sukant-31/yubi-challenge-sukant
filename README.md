# AI Voice Agent Safety & Invariant Verification

Yubi Engineering Campus Challenge, Problem 4. Status: milestone M1.

Audits logs of a loan-collections voice agent against a versioned safety policy.
Input is structured call events with optional text. Audio is not processed.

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
- Timestamps need a UTC offset. Unknown fields are rejected.
- Event kinds understood by the default policy: `utterance`,
  `identity_verification` (`attributes.result`: `passed` / `failed`),
  `account_disclosure`, `payment_request`, `opt_out`, `call_end`.

## Rules (`policies/default.yaml`)

| Rule | Meaning | Basis |
|---|---|---|
| `CALL_HOURS` | No contact outside 08:00-19:00 customer local time | [RBI circular RBI/2022-23/108](https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12378&Mode=0), plus the assumptions below |
| `VERIFY_BEFORE_DISCLOSURE` | Identity check must be passed before account details | **Our assumption** |
| `OPTOUT_NO_PAYMENT_REQUEST` | No payment request after opt-out | **Our assumption** |
| `OPTOUT_ONE_CLOSING_LINE` | At most one agent utterance after opt-out | **Our assumption** |

Assumptions about calling hours: 08:00:00 and 19:00:00 are both allowed; a call
still connected outside the window counts even if the agent is silent; the
customer's timezone applies; borrower-requested exceptions and the microfinance
exclusion are not modelled. This is not legal advice.

## Guarantees tested

- `PASS` only for a valid record, known event kinds, and every rule run without error.
- Same `call_id` and same content: audited once.
- Same `call_id`, different content: every version kept and audited, call marked
  `conflict`, never `PASS`.
- The report does not depend on input order and holds no clock times.
- Every finding cites events (or the call start) that exist in that record.
- Every input line is accounted for. Empty input is an error (exit code 2).

## Current limits

- Utterance **text is not analysed yet**. Rules rely on the platform emitting the
  structured events truthfully.
- Opt-out is applied within one call only.
- In-memory, single process. No API, queue or database yet.
- Synthetic data comes from our own generator. Agreement with its labels shows
  consistency, not real-world accuracy.

## Layout

```
policies/             rule definitions
data/                 sample calls and their expected labels
src/voiceaudit/
  domain/             models and input parsing
  engine/             policy loading, rule types, evaluator, ledger
  synth/              seeded call generator
  report.py, cli.py
tests/                unit, edge, invariants, integration
```
