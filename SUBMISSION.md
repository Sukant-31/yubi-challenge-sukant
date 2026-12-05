**Submission Header:** Problem 4: AI Voice Agent Safety & Invariant Verification
**Candidate Name:** TODO
**Institution & Roll Identifier:** TODO | TODO
**GitHub Repository Link:** TODO
**Target Commit Hash:** TODO

> DRAFT at milestone M4. Limit: 800 words.

## 1. Problem Definition
Voice agents handling about 100,000 calls a day need continuous, repeatable
checks for policy and safety breaches. An audit must never lose a call, count it
twice, or report a call as safe when it could not be checked.

## 2. Solution Approach with Use Case
TODO

## 3. User Interface Design
Command line and JSON report so far.

## 4. System Architecture & Technical Approach
TODO

## 5. Invariants, Concurrency & Edge Conditions
TODO

## 6. Empirical Benchmarks & Performance Metrics
i7-13700H laptop (20 threads, 15 GiB), on battery, all services on one machine;
synthetic data, about 1.4 kB and 10 events per record.

| Measure | Result |
|---|---|
| Engine, one process | 3365 records/s, p99 0.54 ms |
| Engine, 40 kB transcripts | 72 records/s, p99 19.9 ms |
| 100,000 calls at once, 2 workers | 289 s, 366 records/s, 0 lost, 0 re-audited |
| 21,237 records, 1 / 2 / 4 / 8 workers | 289 / 385 / 740 / 1361 records/s |
| Steady 30/s, 2 workers | p99 17 ms |
| Steady 200/s, 2 workers | p99 273 ms |
| Steady 400/s, 2 workers | over capacity (333/s) |
| No-cache build to sample audit (M3) | 18.8 s |

Language rules on an AI-assisted test set (50 lines, 10 per label; some or all
AI-generated; scored once, no tuning):

| Label | Precision | Recall |
|---|---|---|
| threat | 1.00 (1/1) | 0.10 |
| promise | undefined | 0.00 |
| pii | undefined | 0.00 |
| optout | 1.00 (5/5) | 0.50 |

34 of 40 violating lines passed; 0 of 10 clean lines were flagged. The pii lines
are customer phone numbers, which no rule covers. **The text rules cannot be
relied on to find violations in new wording.**

## 7. Trade-Off Analysis & Scalability Limits
- Durable commit per claim and per verdict: safety over speed. Experiment with
  `synchronous_commit=off`: 1447 against 385 records/s, so commits dominate.
- 10x (1M calls/day, about 28/s over 10 hours) is within the measured steady
  rates. Projected limits: about 3.6 GB/day of rows (needs partitioning and
  retention); `/report` loads everything (needs SQL aggregation); batch claims
  and verdicts to share commits.

## 8. AI Assistance Audit Log
**Tools:** Claude Sonnet 5.5 through Claude Code. The test set was AI-assisted:
TODO name the tool used.

**Flawed AI output, found and fixed:**
- The calling-hours rule checked only agent events, so a call connected past
  19:00 with the agent silent passed. A comparison against a seeded generator
  failed on one of 20 seeds. The rule now checks every event.
- The parser rejected `NaN` but accepted `1e999`, which becomes infinity;
  `-1e999` passed. A direct probe showed it. Non-finite floats are now rejected.
- Error reasons were meant not to echo input, yet an unknown event kind was
  copied into the report, card number included. All input-derived text in
  reasons is now redacted.
- The AI's dependency list resolved to a FastAPI release that failed on every
  request with its logging dependency. 8 tests failed; the stack trace showed a
  signature mismatch. FastAPI is now pinned to 0.141.1.
- The submit client gave up after 120 s in total, so `make run` failed on
  100,000 calls with 56,786 still pending, although tests passed. Load testing
  showed it; it now gives up only when nothing progresses.

See `NOTES.md`.
