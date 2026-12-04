**Submission Header:** Problem 4: AI Voice Agent Safety & Invariant Verification
**Candidate Name:** TODO
**Institution & Roll Identifier:** TODO | TODO
**GitHub Repository Link:** TODO
**Target Commit Hash:** TODO

> DRAFT at milestone M1. Limit: 800 words.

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
TODO

## 7. Trade-Off Analysis & Scalability Limits
TODO

## 8. AI Assistance Audit Log
**Tools:** Claude Sonnet 5.5 through Claude Code.

**Flawed AI output:** the calling-hours rule checked only agent events, so a call
that stayed connected past 19:00 with the agent silent was reported PASS. A
randomised comparison against a seeded generator failed on one of 20 seeds. The
rule now checks every event, and a direct test covers the case. See `NOTES.md`.
