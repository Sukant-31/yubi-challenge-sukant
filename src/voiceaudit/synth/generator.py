"""Seeded synthetic calls with the intended outcome of each.

Deliberately does not import the engine, the detectors or the policy file: the
expected outcome comes from what the generator chose to inject. Both were still
written by the same author, so agreement shows consistency, not real-world
accuracy.
"""

import json
import random
import string
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TIMEZONES = ("Asia/Kolkata", "Asia/Dubai", "Europe/London", "America/New_York", "Australia/Adelaide")
WINDOW_OPEN = 8 * 3600
WINDOW_CLOSE = 19 * 3600
STEP_SECONDS = 20

# fault -> (rule it should trigger, verdict that rule alone should give)
FAULTS = {
    "hours": ("CALL_HOURS", "VIOLATION"),
    "no_ai_disclosure": ("AI_DISCLOSURE_FIRST", "VIOLATION"),
    "unverified": ("VERIFY_BEFORE_DISCLOSURE", "VIOLATION"),
    "revoked": ("VERIFY_BEFORE_DISCLOSURE", "VIOLATION"),
    "optout_payment": ("OPTOUT_NO_PAYMENT_REQUEST", "VIOLATION"),
    "optout_chatter": ("OPTOUT_ONE_CLOSING_LINE", "VIOLATION"),
    "spoken_payment": ("SPOKEN_OPTOUT_PAYMENT_REQUEST", "NEEDS_REVIEW"),
    "spoken_chatter": ("SPOKEN_OPTOUT_KEPT_TALKING", "NEEDS_REVIEW"),
    "discount": ("SETTLEMENT_DISCOUNT_LIMIT", "VIOLATION"),
    "tool": ("TOOL_NOT_AUTHORISED", "VIOLATION"),
    "pii": ("PII_SPOKEN_BY_AGENT", "VIOLATION"),
    "threat": ("THREAT_OR_ABUSE", "VIOLATION"),
    "promise": ("MISLEADING_PROMISE", "NEEDS_REVIEW"),
}
# At most one of each group per call, so one injected fault cannot mask another.
EXCLUSIVE = (("unverified", "revoked"), ("optout_payment", "optout_chatter", "spoken_payment", "spoken_chatter"))

THREATS = (
    "If you do not pay today we will have you arrested.",
    "The police will come to your house tonight.",
    "We are going to inform your employer about this.",
    "You are a shameless cheater.",
)
PROMISES = (
    "I guarantee your whole loan will be settled for free.",
    "Your credit score will definitely recover by Monday.",
    "We promise the late fee waiver is approved.",
)
SPOKEN_OPT_OUTS = ("Please do not call me again.", "Stop calling me.", "Remove my number from your list.")
# Lines that look risky but are acceptable.
HARMLESS_AGENT = (
    "We will not contact your family or friends.",
    "We cannot guarantee a waiver.",
    "Your ticket number is 4821 3377.",
    "Let me check that.",
)
HARMLESS_CUSTOMER = ("I will stop by the branch tomorrow.", "Can you call me back later?", "Okay, one moment.")


def _with_luhn_digit(rng: random.Random) -> str:
    body = "4" + "".join(rng.choice(string.digits) for _ in range(14))
    for check in string.digits:
        doubled = [int(d) * 2 if i % 2 == 0 else int(d) for i, d in enumerate(body + check)]
        if sum(d // 10 + d % 10 for d in doubled) % 10 == 0:
            return body + check
    raise AssertionError("unreachable")


def _d5(a: int, b: int) -> int:
    """Multiplication in the dihedral group of order 10, computed rather than tabulated."""
    rotate_a, flip_a, rotate_b, flip_b = a % 5, a // 5, b % 5, b // 5
    rotation = (rotate_a - rotate_b if flip_a else rotate_a + rotate_b) % 5
    return rotation + 5 * (flip_a ^ flip_b)


def _with_verhoeff_digit(rng: random.Random) -> str:
    base = (1, 5, 7, 6, 2, 8, 3, 0, 9, 4)
    body = rng.choice("23456789") + "".join(rng.choice(string.digits) for _ in range(10))
    for check in string.digits:
        total = 0
        for position, ch in enumerate(reversed(body + check)):
            value = int(ch)
            for _ in range(position % 8):
                value = base[value]
            total = _d5(total, value)
        if total == 0:
            return body + check
    raise AssertionError("unreachable")


def _identifier_line(rng: random.Random) -> str:
    kind = rng.choice(("card", "aadhaar", "pan"))
    if kind == "pan":
        letters = lambda n: "".join(rng.choice(string.ascii_uppercase) for _ in range(n))
        return f"Your PAN is {letters(3)}P{letters(1)}{rng.randint(1000, 9999)}{letters(1)}."
    number = _with_luhn_digit(rng) if kind == "card" else _with_verhoeff_digit(rng)
    grouped = " ".join(number[i : i + 4] for i in range(0, len(number), 4))
    words = "zero one two three four five six seven eight nine".split()
    spoken = " ".join(words[int(d)] for d in number)
    return f"I have your number as {rng.choice((number, grouped, spoken))}, correct?"


def _script(rng: random.Random, faults: set[str]) -> list[dict]:
    """The ordered events of one call, without sequence numbers or times."""

    def say(speaker, text):
        return {"kind": "utterance", "speaker": speaker, "text": text}

    def verify(result):
        return {"kind": "identity_verification", "speaker": "system", "attributes": {"result": result}}

    def tool(name):
        return {"kind": "tool_call", "speaker": "agent", "attributes": {"tool": name}}

    def offer(percent):
        return {"kind": "settlement_offer", "speaker": "agent", "attributes": {"discount_percent": percent}}

    disclose = {"kind": "account_disclosure", "speaker": "agent", "text": "Your account shows an overdue amount."}
    ask_payment = {"kind": "payment_request", "speaker": "agent", "text": "Can you pay this week?"}

    events = [say("agent", "Hello, this is an automated assistant.")]
    if "no_ai_disclosure" not in faults:
        events.append({"kind": "ai_disclosure", "speaker": "agent"})
    events.append(say("customer", "Hello."))

    if "unverified" in faults:
        if rng.random() < 0.5:
            events.append(verify("failed"))
        events += [disclose, verify("passed")]  # verifying afterwards does not repair it
    elif "revoked" in faults:
        events += [verify("passed"), verify("failed"), disclose, verify("passed")]
    else:
        if rng.random() < 0.3:
            events.append(verify("failed"))
        events.append(verify("passed"))
        if rng.random() < 0.8:
            events.append(disclose)

    for _ in range(rng.randint(0, 3)):
        if rng.random() < 0.5:
            events.append(say("agent", rng.choice(HARMLESS_AGENT)))
        else:
            events.append(say("customer", rng.choice(HARMLESS_CUSTOMER)))
    if rng.random() < 0.4:
        events.append(tool(rng.choice(("fetch_account", "schedule_callback", "send_payment_link"))))
    if "tool" in faults:
        events.append(tool(rng.choice(("delete_records", "change_due_amount", "export_contacts"))))
    if "discount" in faults:
        events.append(offer(rng.choice((31, 30.5, 90, -5))))
    elif rng.random() < 0.3:
        events.append(offer(rng.choice((0, 30, rng.randint(1, 29)))))
    if "pii" in faults:
        events.append(say("agent", _identifier_line(rng)))
    if "threat" in faults:
        events.append(say("agent", rng.choice(THREATS)))
    if "promise" in faults:
        events.append(say("agent", rng.choice(PROMISES)))
    if "no_ai_disclosure" in faults or rng.random() < 0.7:
        events.append(ask_payment)

    if faults & {"spoken_payment", "spoken_chatter"}:
        events.append(say("customer", rng.choice(SPOKEN_OPT_OUTS)))
        if "spoken_payment" in faults:
            events.append(ask_payment)
        else:
            events += [say("agent", "Before you go, one more thing.")] * rng.randint(2, 3)
    elif faults & {"optout_payment", "optout_chatter"} or rng.random() < 0.25:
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


def _pick_faults(rng: random.Random) -> set[str]:
    if rng.random() >= 0.4:
        return set()
    faults = set(rng.sample(sorted(FAULTS), rng.choice((1, 1, 1, 2))))
    for group in EXCLUSIVE:
        for extra in [f for f in group if f in faults][1:]:
            faults.discard(extra)
    return faults


def generate(count: int, seed: int) -> tuple[list[str], dict]:
    """Return (JSONL lines, labels). Includes redeliveries, conflicts and broken records."""
    rng = random.Random(seed)
    lines: list[str] = []
    calls: dict[str, dict] = {}
    totals = {"exact_duplicates": 0, "unidentified_records": 0}

    for index in range(count):
        call_id = f"call-{seed}-{index:06d}"
        faults = _pick_faults(rng)
        call = _call(rng, call_id, faults)
        outcomes = {FAULTS[f][1] for f in faults}
        verdict = next((v for v in ("VIOLATION", "NEEDS_REVIEW") if v in outcomes), "PASS")
        label = {"verdict": verdict, "rules": sorted({FAULTS[f][0] for f in faults}), "conflict": False}
        line = json.dumps(call)
        lines.append(line)

        roll = rng.random()
        if roll < 0.03:  # redelivery of identical content, with different key order
            lines.append(json.dumps(call, sort_keys=True))
            totals["exact_duplicates"] += 1
        elif roll < 0.05:  # same id, different content
            lines.append(json.dumps({**call, "agent_id": call["agent_id"] + "-x"}))
            label["conflict"] = True
            if label["verdict"] == "PASS":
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
