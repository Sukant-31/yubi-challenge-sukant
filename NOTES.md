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
