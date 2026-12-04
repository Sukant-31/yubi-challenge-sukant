# Notes: real mistakes and how they were found

Only mistakes that actually happened. Feeds the AI Assistance Audit Log.
AI tool: Claude Sonnet 5.5 through Claude Code.

## 1. Guessed the wrong RBI circular URL (M0)
- **Mistake:** While checking the calling-hours source, the AI supplied
  `NotificationUser.aspx?Id=12382` as the expected URL of the 12 August 2022
  recovery-agent circular. It was a guess from memory.
- **How found:** Fetching the page showed "Guidelines on Digital Lending", a
  different (and repealed) circular.
- **Fix:** Followed the link from that page to the correct circular, `Id=12378`
  (RBI/2022-23/108), and read the quoted sentence there.
- **Lesson:** Open a source and read it before citing it.

## 2. Calling-hours rule missed calls that ran past closing time (M1)
- **Mistake:** The AI wrote `CALL_HOURS` to check only the call start and
  *agent* events (`match: {speaker: agent}`). In the same session it wrote a
  generator that labels any call running past 19:00 as a violation. A call that
  started 18:59:50 and stayed connected until 19:01:10, with only customer and
  system events after 19:00, was reported PASS.
- **How found:** `test_engine_agrees_with_what_the_generator_injected[12]`
  failed (1 failed, 89 passed). 19 of the 20 seeds did not hit the case.
- **Fix:** The rule now checks every event of the call, stated as our assumption
  in the policy source note. Added a direct unit test for the silent-agent case.
- **Lesson:** Hand-written examples all had agent speech after 19:00, so only the
  randomised comparison exposed it. It also shows the generator and engine share
  an author but can still disagree.
