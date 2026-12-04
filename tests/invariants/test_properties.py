"""Property-based tests: random inputs checked against independently stated truths."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from hypothesis import given
from hypothesis import strategies as st

from tests.conftest import AI, FAILED, OPT_OUT, PASSED, PAY, ROOT, AGENT, CUSTOMER, make_call, record
from voiceaudit.detectors.pii import find_pii
from voiceaudit.detectors.redact import redact
from voiceaudit.domain.models import Verdict
from voiceaudit.domain.records import parse_record
from voiceaudit.engine.evaluator import audit_record

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(), inner, max_size=4),
    max_leaves=12,
)


@given(st.binary(max_size=400))
def test_no_bytes_can_crash_or_pass(policy, raw):
    assert audit_record(parse_record(raw), policy).verdict is Verdict.NEEDS_REVIEW


@given(st.sampled_from(["call_id", "agent_id", "started_at", "customer_timezone", "events"]), json_values)
def test_replacing_any_field_with_junk_never_crashes(policy, name, junk):
    data = {**make_call(), name: junk}
    parsed = parse_record(json.dumps(data).encode())
    result = audit_record(parsed, policy)
    assert parsed.call is not None or result.verdict is Verdict.NEEDS_REVIEW


@given(st.lists(st.sampled_from([AI, PASSED, FAILED, PAY, OPT_OUT, AGENT, CUSTOMER]), min_size=1, max_size=14))
def test_order_rules_match_a_plain_restatement(policy, events):
    result = audit_record(record(make_call(*events)), policy)
    found = {f.rule_id for f in result.findings}

    unverified = unannounced = late_payment = False
    for i, event in enumerate(events):
        if event == PAY:
            checks = [e for e in events[:i] if e in (PASSED, FAILED)]
            unverified |= not checks or checks[-1] == FAILED
            unannounced |= AI not in events[:i]
            late_payment |= OPT_OUT in events[:i]
    chatter = OPT_OUT in events and events[events.index(OPT_OUT) :].count(AGENT) > 1

    assert ("VERIFY_BEFORE_DISCLOSURE" in found) == unverified
    assert ("AI_DISCLOSURE_FIRST" in found) == unannounced
    assert ("OPTOUT_NO_PAYMENT_REQUEST" in found) == late_payment
    assert ("OPTOUT_ONE_CLOSING_LINE" in found) == chatter
    assert (result.verdict is Verdict.PASS) == (not (unverified or unannounced or late_payment or chatter))


@given(
    st.datetimes(min_value=datetime(2000, 1, 1), max_value=datetime(2035, 1, 1)),
    st.integers(min_value=-12 * 60, max_value=14 * 60),
)
def test_calling_hours_for_any_instant_and_offset_notation(policy, utc, offset_minutes):
    shown = utc.replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(minutes=offset_minutes)))
    result = audit_record(record(make_call(start=shown.isoformat(), zone="Asia/Kolkata", step=0)), policy)
    local = utc + timedelta(hours=5, minutes=30)  # India has had no DST in this range
    since_midnight = local - local.replace(hour=0, minute=0, second=0, microsecond=0)
    inside = timedelta(hours=8) <= since_midnight <= timedelta(hours=19)
    assert (result.verdict is Verdict.PASS) == inside


@given(st.text(max_size=300))
def test_redacted_text_never_contains_a_number(text):
    assert not any(ch.isnumeric() for ch in redact(text, limit=10_000))


@st.composite
def spoken_card(draw):
    body = "4" + draw(st.text("0123456789", min_size=14, max_size=14))
    total = sum(sum(divmod(int(d) * (2 if i % 2 == 0 else 1), 10)) for i, d in enumerate(body))
    number = body + str(-total % 10)
    separator = draw(st.sampled_from(["", " ", "-", ", ", " - "]))
    return separator.join(number[i : i + 4] for i in range(0, 16, 4))


@given(spoken_card())
def test_any_valid_card_is_found_inside_a_sentence(card):
    assert "card" in find_pii(f"Sure, the card is {card} thank you")


def test_report_is_byte_identical_across_processes_with_different_hash_seeds():
    def run(hash_seed):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONPATH": str(ROOT / "src")}
        command = [sys.executable, "-m", "voiceaudit", "audit", "--input", "data/sample.jsonl"]
        return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, check=True).stdout

    assert run("1") == run("2")
