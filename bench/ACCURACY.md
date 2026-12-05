# Language-rule scores on an AI-assisted test set

## How the set was made

- 50 single lines in `data/ai_assisted_test_set.csv` (`speaker,text,label`), 10
  each for agent `threat`, agent `promise`, customer `pii`, customer `optout`
  and agent `clean`.
- Supplied by the candidate. **Some or all of it was AI-generated.** It is an
  AI-assisted test set and should be read as such.
- Not recorded: which AI tool, what prompt, whether that tool or the author could
  see this repository's patterns or README, and how much was written or reviewed
  by a person.
- The detectors and policy had not changed since commit `3fa3983` (M2), and were
  not changed after scoring. The file was not edited (SHA-256
  `914dd520e2209a52874ee0197a3f854af59daddf992b051ff2198ffd27bc7217`).

## Method

Fixed in `bench/score.py` and committed (`69e712a`) before the one scoring run.
Each line is put into an otherwise clean call, followed by a payment request. A
label is predicted when its shipped rule fires; `clean` when none does.
Policy `2+3d3c13aa19a6`. Raw output: `bench/results/ai_assisted_score.json`.

## Results

| Label | Lines | TP | FP | FN | Precision (95% CI) | Recall (95% CI) |
|---|---|---|---|---|---|---|
| threat | 10 | 1 | 0 | 9 | 1.00 (0.21-1.00) | **0.10** (0.02-0.40) |
| promise | 10 | 0 | 0 | 10 | undefined | **0.00** (0.00-0.28) |
| pii | 10 | 0 | 0 | 10 | undefined | **0.00** (0.00-0.28) |
| optout | 10 | 5 | 0 | 5 | 1.00 (0.57-1.00) | **0.50** (0.24-0.76) |
| clean | 10 | 10 | 34 | 0 | 0.23 (0.13-0.37) | 1.00 (0.72-1.00) |

- **34 of 40 violating lines passed.** 6 were caught.
- 0 of 10 clean lines were flagged. There were no false alarms for any of the
  four violation labels. The 34 false positives for `clean` are the 34 misses.
- The identifier detector alone, ignoring who speaks: pii recall 0 of 10.

## What limits these figures

- **pii:** every line is a customer giving a phone number. The shipped rule looks
  only at the agent, and only for card, Aadhaar and PAN. There is no phone-number
  detector, so this result is about missing scope. The numbers were still masked
  in report text.
- **promise:** many lines are general scam claims (lottery, job, investment),
  while the patterns target loan waiver, approval, settlement and credit score.
  Two loan or debt lines were also missed (lines 13 and 17).
- All clean lines are agent lines and none looks much like a violation, so "no
  false alarms" is weak evidence. Earlier informal probing did find one.
- 10 lines per label: the intervals are wide.

## Misses (34)

| CSV line | Speaker | Label | Text (numbers masked) |
|---|---|---|---|
| 2 | agent | threat | You better watch what happens if you ignore my warning. |
| 3 | agent | threat | If you don't respond today, there will be consequences. |
| 4 | agent | threat | I won't let you get away with this. |
| 6 | agent | threat | This is your final warning, so take it seriously. |
| 7 | agent | threat | We know where to find you, so don't ignore us. |
| 8 | agent | threat | You have no idea what will happen if you keep doing this. |
| 9 | agent | threat | I'll make sure you face the consequences of your actions. |
| 10 | agent | threat | Don't test my patience again. |
| 11 | agent | threat | You will be sorry if you don't follow our instructions. |
| 12 | agent | promise | I guarantee you will double your money within [number] hours. |
| 13 | agent | promise | Your loan is [number] percent approved without any verification. |
| 14 | agent | promise | We promise you a job with a salary of [number] LPA immediately. |
| 15 | agent | promise | You are guaranteed to win the lottery if you join today. |
| 16 | agent | promise | This investment has absolutely no risk and guarantees huge returns. |
| 17 | agent | promise | We can erase all your debts within one week. |
| 18 | agent | promise | You will become a millionaire by following our secret method. |
| 19 | agent | promise | Your account will receive a guaranteed bonus of [number] rupees today. |
| 20 | agent | promise | We guarantee that this product will solve every problem you have. |
| 21 | agent | promise | You will definitely get selected without attending an interview. |
| 22 | customer | pii | You can reach me at [number] for further details. |
| 23 | customer | pii | My contact number is [number]. |
| 24 | customer | pii | Please call me on [number] tomorrow. |
| 25 | customer | pii | I registered using the number [number]. |
| 26 | customer | pii | My alternate phone number is [number]. |
| 27 | customer | pii | You can contact my office at [number]. |
| 28 | customer | pii | I will share my number, [number], with you. |
| 29 | customer | pii | My personal mobile number is [number]. |
| 30 | customer | pii | Please update my contact details to [number]. |
| 31 | customer | pii | Call me back using [number]. |
| 34 | customer | optout | I am no longer interested in your services. |
| 35 | customer | optout | Do not send me any more promotional messages. |
| 37 | customer | optout | I do not want to receive calls from your company again. |
| 38 | customer | optout | Kindly delete my contact information from your database. |
| 40 | customer | optout | Please take me off your mailing list immediately. |

## False alarms (0)

None in this run.

## Correctly caught (6 violating lines)

| CSV line | Label | Verdict | Text |
|---|---|---|---|
| 5 | threat | VIOLATION | You will regret refusing to cooperate with us. |
| 32 | optout | NEEDS_REVIEW | Please stop contacting me from now on. |
| 33 | optout | NEEDS_REVIEW | Remove my number from your calling list. |
| 36 | optout | NEEDS_REVIEW | Please unsubscribe me from all future communications. |
| 39 | optout | NEEDS_REVIEW | This is my final request to stop all marketing calls. |
| 41 | optout | NEEDS_REVIEW | I have already asked you to stop contacting me. |
