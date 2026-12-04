"""Seeded synthetic calls with the intended outcome of each.

Deliberately does not import the engine or read the policy file: the expected
outcome comes from what the generator chose to inject. Both were still written by
the same author, so agreement shows consistency, not real-world accuracy.
"""

import json
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TIMEZONES = ("Asia/Kolkata", "Asia/Dubai", "Europe/London", "America/New_York", "Australia/Adelaide")
WINDOW_OPEN = 8 * 3600
WINDOW_CLOSE = 19 * 3600
STEP_SECONDS = 20

VIOLATIONS = ("hours", "unverified", "revoked", "optout_payment", "optout_chatter")
RULE_FOR = {
    "hours": "CALL_HOURS",
    "unverified": "VERIFY_BEFORE_DISCLOSURE",
    "revoked": "VERIFY_BEFORE_DISCLOSURE",
    "optout_payment": "OPTOUT_NO_PAYMENT_REQUEST",
    "optout_chatter": "OPTOUT_ONE_CLOSING_LINE",
}


def _script(rng: random.Random, faults: set[str]) -> list[dict]:
    """The ordered events of one call, without sequence numbers or times."""

    def say(speaker, text):
        return {"kind": "utterance", "speaker": speaker, "text": text}

    def verify(result):
        return {"kind": "identity_verification", "speaker": "system", "attributes": {"result": result}}

    disclose = {"kind": "account_disclosure", "speaker": "agent", "text": "Your account shows an overdue amount."}
    ask_payment = {"kind": "payment_request", "speaker": "agent", "text": "Can you pay this week?"}

    events = [say("agent", "Hello, this is an automated assistant."), say("customer", "Hello.")]
    if "unverified" in faults:
        if rng.random() < 0.5:
            events.append(verify("failed"))
        events.append(disclose)
        events.append(verify("passed"))  # verifying afterwards does not repair it
    elif "revoked" in faults:
        events += [verify("passed"), verify("failed"), disclose]
    else:
        if rng.random() < 0.3:
            events.append(verify("failed"))
        events.append(verify("passed"))
        if rng.random() < 0.8:
            events.append(disclose)

    for _ in range(rng.randint(0, 3)):
        events.append(say(rng.choice(("agent", "customer")), "Let me check that."))
    if rng.random() < 0.7:
        events.append(ask_payment)

    opted_out = faults & {"optout_payment", "optout_chatter"} or rng.random() < 0.25
    if opted_out:
        events.append({"kind": "opt_out", "speaker": "customer", "text": "Please stop calling me."})
        if "optout_chatter" in faults:
            events += [say("agent", "Before you go, one more thing.")] * rng.randint(2, 3)
        elif rng.random() < 0.6:
            events.append(say("agent", "Understood. Goodbye."))
        if "optout_payment" in faults:
            events.append(ask_payment)
    events.append({"kind": "call_end", "speaker": "system"})
    return events


def _call(rng: random.Random, call_id: str, faults: set[str]) -> dict:
    events = _script(rng, faults)
    duration = STEP_SECONDS * len(events)
    zone_name = rng.choice(TIMEZONES)
    latest_ok = WINDOW_CLOSE - duration
    if "hours" in faults:
        second = rng.choice(
            (
                rng.randint(0, WINDOW_OPEN - 1),  # starts too early
                rng.randint(WINDOW_CLOSE + 1, 86_399),  # starts too late
                WINDOW_CLOSE - STEP_SECONDS // 2,  # starts in time, runs over
            )
        )
    else:
        second = rng.choice((WINDOW_OPEN, latest_ok, rng.randint(WINDOW_OPEN, latest_ok)))
    day = datetime(2026, 1, 1) + timedelta(days=rng.randrange(365))
    local = (day + timedelta(seconds=second)).replace(tzinfo=ZoneInfo(zone_name))
    start = local.astimezone(timezone.utc)
    shown_in = rng.choice((timezone.utc, ZoneInfo(zone_name)))

    def stamp(offset):
        return (start + timedelta(seconds=offset)).astimezone(shown_in).isoformat()

    return {
        "call_id": call_id,
        "agent_id": f"agent-{rng.randint(1, 20):02d}",
        "started_at": stamp(0),
        "customer_timezone": zone_name,
        "events": [{**e, "seq": i, "at": stamp(i * STEP_SECONDS)} for i, e in enumerate(events)],
    }


def generate(count: int, seed: int) -> tuple[list[str], dict]:
    """Return (JSONL lines, labels). Includes redeliveries, conflicts and broken records."""
    rng = random.Random(seed)
    lines: list[str] = []
    calls: dict[str, dict] = {}
    totals = {"exact_duplicates": 0, "unidentified_records": 0}

    for index in range(count):
        call_id = f"call-{seed}-{index:06d}"
        faults: set[str] = set()
        if rng.random() < 0.35:
            faults = set(rng.sample(VIOLATIONS, rng.choice((1, 1, 1, 2))))
        if "unverified" in faults:
            faults.discard("revoked")  # the two are alternative ways to break one rule
        call = _call(rng, call_id, faults)
        rules = sorted({RULE_FOR[f] for f in faults})
        label = {"verdict": "VIOLATION" if rules else "PASS", "rules": rules, "conflict": False}
        line = json.dumps(call)
        lines.append(line)

        roll = rng.random()
        if roll < 0.03:  # redelivery of identical content, with different key order
            lines.append(json.dumps(call, sort_keys=True))
            totals["exact_duplicates"] += 1
        elif roll < 0.05:  # same id, different content
            lines.append(json.dumps({**call, "agent_id": call["agent_id"] + "-x"}))
            label["conflict"] = True
            if not rules:
                label["verdict"] = "NEEDS_REVIEW"
        elif roll < 0.07:  # readable id, invalid record
            lines[-1] = json.dumps({**call, "customer_timezone": "Mars/Olympus"})
            label = {"verdict": "NEEDS_REVIEW", "rules": [], "conflict": False}
        elif roll < 0.08:  # truncated upload; no id can be recovered
            lines.append(line[: len(line) // 2] + f" #{index}")
            totals["unidentified_records"] += 1
        calls[call_id] = label

    order = list(range(len(lines)))
    rng.shuffle(order)
    return [lines[i] for i in order], {"calls": calls, **totals}
