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

## 3. Cleanup command stopped by a safety check (M1)
- **Mistake:** The AI put a recursive delete of a shell-variable path in the same
  command as the docs, commit and timing steps.
- **How found:** Claude Code's safety check refused the whole command. A second
  attempt with a long inline script was also refused because it could not be parsed.
- **Fix:** Wrote files with the editor tool, ran git separately, and cloned into a
  new `mktemp` directory so nothing had to be deleted.
- **Lesson:** Do not bundle unrelated steps, and do not delete when a fresh
  directory works.

## 4. `-1e999` slipped past the non-finite number check (M1 bug, found in M2)
- **Mistake:** The AI rejected `NaN` and `Infinity` through `parse_constant` but
  missed that a literal like `-1e999` is an ordinary float that becomes
  `-inf`. The call was reported PASS. A limit rule could be fooled by it.
- **How found:** Re-reading the parser before writing the numeric limit rule,
  then running a probe that printed `PASS {'x': -inf}`.
- **Fix:** A `parse_float` hook rejects any non-finite result. Two tests.

## 5. Identifiers echoed into the report (M1 bug, found in M2)
- **Mistake:** A comment and a test said error text does not echo input values,
  but the AI only tested one field. Unknown event kinds were copied verbatim; a
  card number used as `kind` appeared in the report.
- **How found:** The same probe script, while preparing redaction.
- **Fix:** Input-derived parts of review reasons (event kinds, field and
  attribute names) are redacted. Tests for all three routes.
- **Lesson:** Test a "never leaks" claim through every route, not one.

## 6. Three wrong test expectations (M2)
- **Mistake:** In the first M2 run, 3 tests failed (160 passed). One spoken card
  number had 15 digits, one "spaced letters" input lacked a space between two
  letters, and one expected two spaced letters to be joined although the code
  requires three.
- **How found:** Test run, then checking each input against the intended rule.
- **Fix:** Corrected the inputs. The three-letter minimum is listed as a limit.

## 7. Pinned versions that did not work together (M3)
- **Mistake:** The AI added `fastapi` unversioned and locked whatever the
  resolver chose: FastAPI 0.165.1 with opentelemetry-api 1.46.0. Both satisfied
  the declared ranges, and the image built, but every HTTP request raised
  `TypeError: get_logger() takes 1 positional argument but 3 ... were given`.
- **How found:** First M3 test run: 8 failed, 171 passed. Read the traceback and
  compared the called signature with the installed one.
- **Fix:** Queried PyPI for the newest FastAPI without the OpenTelemetry
  dependency and pinned `fastapi==0.141.1`; the lockfiles were regenerated.
- **Lesson:** A hash-locked build is reproducible, not necessarily working. Only
  a test that sends a real request showed this.

## 8. `make run` failed on a day's volume (M3 bug, found in M4)
- **Mistake:** The AI gave the submit client a 120 s limit on the *whole* wait.
  Any batch needing longer made `make run` exit with an error, although the
  workers were fine. All 179 tests passed; none used a large batch.
- **How found:** Running the committed code on 100,000 calls:
  `error: 56786 records still pending after 120s`.
- **Fix:** Give up only when nothing finishes for 120 s. Two unit tests. The same
  file then completed (`make run` exit 0 after 292 s).

## 9. Long job run in the foreground (M4)
- **Mistake:** The AI started the 100,000-call run as a foreground command with
  no log file. It was interrupted and left a running stack, an empty report file
  and no timing.
- **How found:** The user interrupted and asked for a check of leftovers.
- **Fix:** Saved logs, removed the stack, regenerated the input, ran in the
  background with logs. Result files are only renamed into place on success.

## 10. Unrelated container names almost committed (M4)
- **Mistake:** The AI's environment capture listed every running container,
  including those of an unrelated private project, into a results file meant for
  a repository that may be public.
- **How found:** Reviewing the result files before committing them.
- **Fix:** Removed the names by hand (marked in the file); the script now records
  only a count.

## 11. Asked for a `pii` label without saying what it covers (M4)
- **Mistake:** The AI asked for test lines labelled `pii` ("personal data") and
  gave no scope: the shipped rule covers only card, Aadhaar and PAN numbers, read
  out by the agent. All 10 `pii` lines supplied were customers giving phone
  numbers.
- **How found:** Checking the file's speaker and label counts before scoring.
- **Effect:** pii recall 0 of 10. It shows missing coverage (no phone-number
  detector) and says nothing about the checksum detectors.
- **Not changed:** No rules were altered after seeing the set.

## 12. Redaction claim was false, and a card number could leak through `seq` (M6)
- **Mistake:** The README (since M2) said excerpts and error reasons "contain no
  numbers". Reasons such as `event seq 0 is not strictly increasing` do. Worse,
  `seq` had no upper limit, so a card number sent as `seq` was copied into the
  report. This is the third route for the same leak (see note 5).
- **How found:** Re-reading the claim while writing SUBMISSION.md, then probing
  it. An earlier check on generated data saw no numbers only because the
  generator never produces that error.
- **Fix:** `seq` is limited to 0-999999; two tests; claim reworded.
- **Lesson:** Check a privacy claim against the code that writes messages, not
  against sample output.

## 13. Browser check failed after all its checks passed (dashboard)
- **Mistake:** the check script stopped only Chrome's main process and then
  deleted its profile folder, while child processes were still writing to it.
  The folder was also in the system temp directory, outside the project.
- **How found:** the first run passed; in a fresh clone all six checks printed
  `ok` and the command still exited with `ENOTEMPTY`.
- **Fix:** kill Chrome's whole process group, retry the delete, keep the profile
  under `out/`. Five runs in a row then exited 0.
- **Lesson:** one successful run does not show a script is reliable; check the
  exit code, not only the printed lines.
