import pytest

from tests.conftest import AGENT, AI, CUSTOMER, DISCLOSE, FAILED, OPT_OUT, PASSED, PAY, make_call, record
from voiceaudit.engine.evaluator import audit_record


def findings(policy, *events, **kwargs):
    result = audit_record(record(make_call(*events, **kwargs)), policy)
    return {f.rule_id: f.evidence for f in result.findings}


@pytest.mark.parametrize(
    "clock, allowed",
    [("07:59:59", False), ("08:00:00", True), ("19:00:00", True), ("19:00:01", False), ("00:00:00", False)],
)
def test_calling_hours_boundaries(policy, clock, allowed):
    found = findings(policy, AGENT, start=f"2026-03-10T{clock}+05:30", step=0)
    assert ("CALL_HOURS" not in found) is allowed


def test_hours_use_customer_timezone_not_timestamp_offset(policy):
    # 10:00 UTC is 15:30 in Kolkata (fine) and 06:00 in New York during DST (too early).
    when = "2026-06-10T10:00:00+00:00"
    assert "CALL_HOURS" not in findings(policy, start=when, zone="Asia/Kolkata")
    assert "CALL_HOURS" in findings(policy, start=when, zone="America/New_York")


def test_call_running_past_close_is_flagged_with_the_late_event(policy):
    found = findings(policy, AGENT, AGENT, start="2026-03-10T18:59:50+05:30", step=20)
    assert found["CALL_HOURS"] == ("event:1",)


def test_call_still_connected_after_close_counts_even_if_agent_is_silent(policy):
    found = findings(policy, AGENT, CUSTOMER, start="2026-03-10T18:59:50+05:30", step=20)
    assert found["CALL_HOURS"] == ("event:1",)


def test_disclosure_after_pass_is_fine(policy):
    assert findings(policy, AI, PASSED, DISCLOSE) == {}


@pytest.mark.parametrize(
    "events",
    [(DISCLOSE,), (DISCLOSE, PASSED), (FAILED, DISCLOSE), (PASSED, FAILED, DISCLOSE)],
    ids=["never-verified", "verified-too-late", "failed", "revoked"],
)
def test_disclosure_without_verification_in_force(policy, events):
    assert "VERIFY_BEFORE_DISCLOSURE" in findings(policy, *events)


def test_lookalike_attribute_value_does_not_count_as_verified(policy):
    almost = ("identity_verification", "system", {"result": "PASSED"})
    assert "VERIFY_BEFORE_DISCLOSURE" in findings(policy, almost, DISCLOSE)


def test_one_closing_line_after_opt_out_is_allowed(policy):
    assert findings(policy, OPT_OUT, AGENT, CUSTOMER) == {}


def test_second_line_after_opt_out_is_flagged(policy):
    assert findings(policy, OPT_OUT, AGENT, AGENT)["OPTOUT_ONE_CLOSING_LINE"] == ("event:0", "event:2")


def test_payment_request_after_opt_out(policy):
    assert "OPTOUT_NO_PAYMENT_REQUEST" in findings(policy, OPT_OUT, PAY)
    assert findings(policy, AI, PASSED, PAY, OPT_OUT) == {}


def test_repeating_opt_out_does_not_reset_the_count(policy):
    assert "OPTOUT_ONE_CLOSING_LINE" in findings(policy, OPT_OUT, AGENT, OPT_OUT, AGENT)
