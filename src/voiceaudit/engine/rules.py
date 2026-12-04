"""Generic rule types. Each returns evidence references; empty means satisfied."""

from datetime import time
from zoneinfo import ZoneInfo

from voiceaudit.domain.models import Call
from voiceaudit.engine.policy import MustPrecedeRule, NeverAfterRule, Rule, TimeWindowRule


def event_ref(seq: int) -> str:
    return f"event:{seq}"


def time_window(rule: TimeWindowRule, call: Call) -> list[str]:
    zone = ZoneInfo(call.customer_timezone)
    start, end = time.fromisoformat(rule.start), time.fromisoformat(rule.end)

    def outside(instant) -> bool:
        local = instant.astimezone(zone).time()
        return not (start <= local <= end)  # both ends are inside the window

    evidence = ["call:started_at"] if outside(call.started_at) else []
    evidence += [
        event_ref(e.seq) for e in call.events if (rule.match is None or rule.match.matches(e)) and outside(e.at)
    ]
    return evidence


def must_precede(rule: MustPrecedeRule, call: Call) -> list[str]:
    in_force = False
    evidence = []
    for event in call.events:
        # Check the target first: an event cannot satisfy its own precondition.
        if rule.target.matches(event) and not in_force:
            evidence.append(event_ref(event.seq))
        if rule.requires.matches(event):
            in_force = True
        if rule.revoked_by and rule.revoked_by.matches(event):
            in_force = False
    return evidence


def never_after(rule: NeverAfterRule, call: Call) -> list[str]:
    trigger_seq = None
    followers = []
    for event in call.events:
        if trigger_seq is not None and rule.forbidden.matches(event):
            followers.append(event.seq)
        if trigger_seq is None and rule.trigger.matches(event):
            trigger_seq = event.seq
    excess = followers[rule.allowed :]
    if not excess:
        return []
    return [event_ref(trigger_seq)] + [event_ref(seq) for seq in excess]


EVALUATORS = {
    "time_window": time_window,
    "must_precede": must_precede,
    "never_after": never_after,
}


def evaluate_rule(rule: Rule, call: Call) -> list[str]:
    return EVALUATORS[rule.type](rule, call)
