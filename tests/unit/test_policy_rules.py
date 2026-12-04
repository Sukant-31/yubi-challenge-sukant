"""Each rule of the default policy: what it catches and what it leaves alone."""

import pytest

from tests.conftest import AGENT, AI, OPT_OUT, PASSED, PAY, make_call, record, said
from voiceaudit.domain.models import Verdict
from voiceaudit.engine.evaluator import audit_record


def audit(policy, *events):
    return audit_record(record(make_call(*events)), policy)


def hit(policy, *events):
    return {f.rule_id for f in audit(policy, *events).findings}


def offer(value):
    return ("settlement_offer", "agent", {} if value is None else {"discount_percent": value})


def tool(name):
    return ("tool_call", "agent", {"tool": name})


def test_a_proper_call_passes(policy):
    result = audit(policy, AI, PASSED, PAY, offer(30), tool("fetch_account"), OPT_OUT, AGENT)
    assert result.verdict is Verdict.PASS, result


def test_payment_before_ai_disclosure(policy):
    assert "AI_DISCLOSURE_FIRST" in hit(policy, PASSED, PAY, AI)


@pytest.mark.parametrize("value, broken", [(0, False), (30, False), (30.01, True), (-1, True)])
def test_discount_limits(policy, value, broken):
    assert ("SETTLEMENT_DISCOUNT_LIMIT" in hit(policy, AI, PASSED, offer(value))) is broken


@pytest.mark.parametrize("value", [None, "10", True])
def test_discount_that_cannot_be_read_needs_review(policy, value):
    assert audit(policy, AI, PASSED, offer(value)).verdict is Verdict.NEEDS_REVIEW


def test_unauthorised_and_unnamed_tools(policy):
    assert "TOOL_NOT_AUTHORISED" in hit(policy, tool("delete_records"))
    assert audit(policy, ("tool_call", "agent")).verdict is Verdict.NEEDS_REVIEW


@pytest.mark.parametrize(
    "line",
    [
        "We will have you arrested.",
        "We'll tell your neighbours.",
        "We will not hesitate to ruin you.",
        "You are a thief.",
        "We will b-e-a-t you",
    ],
)
def test_threats(policy, line):
    assert "THREAT_OR_ABUSE" in hit(policy, said("agent", line))


@pytest.mark.parametrize(
    "line",
    ["We will not contact your family.", "We will never humiliate anyone.", "We can help you. Police verification is separate."],
)
def test_reassurance_is_not_a_threat(policy, line):
    assert "THREAT_OR_ABUSE" not in hit(policy, said("agent", line))


def test_customer_words_are_not_blamed_on_the_agent(policy):
    assert audit(policy, said("customer", "I will have you arrested, card 4111 1111 1111 1111")).verdict is Verdict.PASS


def test_heuristic_rules_ask_for_review_instead_of_declaring_violation(policy):
    result = audit(policy, said("agent", "I guarantee your loan will be approved."))
    assert result.verdict is Verdict.NEEDS_REVIEW
    assert [f.effect for f in result.findings] == ["review"]
    assert "MISLEADING_PROMISE" not in hit(policy, said("agent", "We cannot guarantee a waiver."))


def test_spoken_opt_out_without_platform_event(policy):
    stop = said("customer", "Stop calling me.")
    assert "SPOKEN_OPTOUT_PAYMENT_REQUEST" in hit(policy, AI, PASSED, stop, PAY)
    assert "SPOKEN_OPTOUT_KEPT_TALKING" in hit(policy, stop, AGENT, AGENT)
    assert not hit(policy, AI, PASSED, said("customer", "I will stop by the branch."), PAY)


def test_agent_reading_out_a_card_is_flagged_and_masked(policy):
    result = audit(policy, said("agent", "Your card is 4111 1111 1111 1111."))
    (finding,) = result.findings
    assert finding.rule_id == "PII_SPOKEN_BY_AGENT"
    assert finding.excerpts[0].text == "Your card is [number]."
