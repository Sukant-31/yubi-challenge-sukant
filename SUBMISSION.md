**Submission Header:** Problem 4: AI Voice Agent Safety & Invariant Verification
**Candidate Name:** TODO
**Institution & Roll Identifier:** TODO | TODO
**GitHub Repository Link:** TODO
**Target Commit Hash:** TODO

> DRAFT at milestone M3. Limit: 800 words.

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
TODO: load and accuracy results (M4). Measured so far on an i7-13700H laptop:
no-cache build to finished sample audit, 18.8 s.

## 7. Trade-Off Analysis & Scalability Limits
TODO

## 8. AI Assistance Audit Log
**Tools:** Claude Sonnet 5.5 through Claude Code.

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

See `NOTES.md`.
