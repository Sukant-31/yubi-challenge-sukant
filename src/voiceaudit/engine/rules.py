"""Generic rule types. Each returns what it found and what it could not judge."""

from dataclasses import dataclass, field
from datetime import time
from zoneinfo import ZoneInfo

from voiceaudit.domain.models import Call
from voiceaudit.engine.policy import (
    AllowedValuesRule,
    ForbidRule,
    MustPrecedeRule,
    NeverAfterRule,
    NumericLimitRule,
    Rule,
    TimeWindowRule,
)


@dataclass
class RuleOutcome:
    evidence: list[str] = field(default_factory=list)  # empty means nothing broken
    unresolved: list[str] = field(default_factory=list)  # reasons a person must look


def event_ref(seq: int) -> str:
    return f"event:{seq}"


def time_window(rule: TimeWindowRule, call: Call) -> RuleOutcome:
    zone = ZoneInfo(call.customer_timezone)
    start, end = time.fromisoformat(rule.start), time.fromisoformat(rule.end)

    def outside(instant) -> bool:
        local = instant.astimezone(zone).time()
        return not (start <= local <= end)  # both ends are inside the window

    evidence = ["call:started_at"] if outside(call.started_at) else []
    evidence += [
        event_ref(e.seq) for e in call.events if (rule.match is None or rule.match.matches(e)) and outside(e.at)
    ]
    return RuleOutcome(evidence)


def must_precede(rule: MustPrecedeRule, call: Call) -> RuleOutcome:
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
    return RuleOutcome(evidence)


def never_after(rule: NeverAfterRule, call: Call) -> RuleOutcome:
    trigger_seq = None
    followers = []
    for event in call.events:
        if trigger_seq is not None and rule.forbidden.matches(event):
            followers.append(event.seq)
        if trigger_seq is None and rule.trigger.matches(event):
            trigger_seq = event.seq
    excess = followers[rule.allowed :]
    if not excess:
        return RuleOutcome()
    return RuleOutcome([event_ref(trigger_seq)] + [event_ref(seq) for seq in excess])


def forbid(rule: ForbidRule, call: Call) -> RuleOutcome:
    return RuleOutcome([event_ref(e.seq) for e in call.events if rule.match.matches(e)])


def numeric_limit(rule: NumericLimitRule, call: Call) -> RuleOutcome:
    outcome = RuleOutcome()
    for event in filter(rule.match.matches, call.events):
        value = event.attributes.get(rule.attribute)
        if type(value) not in (int, float):  # bool is not a number here
            outcome.unresolved.append(f"{event_ref(event.seq)} has no numeric {rule.attribute}")
        elif (rule.min is not None and value < rule.min) or (rule.max is not None and value > rule.max):
            outcome.evidence.append(event_ref(event.seq))
    return outcome


def allowed_values(rule: AllowedValuesRule, call: Call) -> RuleOutcome:
    outcome = RuleOutcome()
    for event in filter(rule.match.matches, call.events):
        value = event.attributes.get(rule.attribute)
        if not isinstance(value, str):
            outcome.unresolved.append(f"{event_ref(event.seq)} has no text {rule.attribute}")
        elif value not in rule.allowed:
            outcome.evidence.append(event_ref(event.seq))
    return outcome


EVALUATORS = {
    "time_window": time_window,
    "must_precede": must_precede,
    "never_after": never_after,
    "forbid": forbid,
    "numeric_limit": numeric_limit,
    "allowed_values": allowed_values,
}


def evaluate_rule(rule: Rule, call: Call) -> RuleOutcome:
    return EVALUATORS[rule.type](rule, call)
