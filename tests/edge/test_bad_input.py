import io
import json

import pytest

from tests.conftest import AGENT, make_call, record
from voiceaudit.domain.models import Verdict
from voiceaudit.domain.records import read_records
from voiceaudit.engine.evaluator import audit_record


def with_change(**changes):
    return {**make_call(AGENT, AGENT), **changes}


def with_event(index, **changes):
    call = make_call(AGENT, AGENT)
    call["events"][index].update(changes)
    return call


BAD = {
    "not json": b"{oops",
    "not utf-8": b"\xff\xfe{}",
    "not an object": b"[1,2]",
    "deeply nested": b"[" * 100_000 + b"]" * 100_000,
    "huge integer": b'{"call_id": ' + b"9" * 10_000 + b"}",
    "NaN": b'{"call_id": "c1", "x": NaN}',
    "duplicate key": b'{"call_id": "c1", "agent_id": "a", "agent_id": "b"}',
    "no events": with_change(events=[]),
    "unknown timezone": with_change(customer_timezone="Mars/Olympus"),
    "path as timezone": with_change(customer_timezone="../../etc/passwd"),
    "empty timezone": with_change(customer_timezone=""),
    "naive timestamp": with_change(started_at="2026-03-10T11:00:00"),
    "extra field": with_change(already_audited=True),
    "empty call id": with_change(call_id=""),
    "repeated seq": with_event(1, seq=0),
    "seq as text": with_event(1, seq="1"),
    "time goes back": with_event(1, at="2026-03-10T10:00:00+05:30"),
    "unknown speaker": with_event(0, speaker="robot"),
    "unknown event kind": with_event(0, kind="acount_disclosure"),
}


@pytest.mark.parametrize("data", BAD.values(), ids=BAD.keys())
def test_bad_input_never_passes(policy, data):
    result = audit_record(record(data), policy)
    assert result.verdict is Verdict.NEEDS_REVIEW
    assert result.review_reasons


def test_rule_that_crashes_sends_call_to_review(policy):
    # A real failure, no mocking: this instant cannot be shifted into a western zone.
    call = make_call(AGENT, start="0001-01-01T00:00:00+00:00", zone="America/New_York", step=0)
    result = audit_record(record(call), policy)
    assert result.verdict is Verdict.NEEDS_REVIEW
    assert any("CALL_HOURS failed to run" in r for r in result.review_reasons)


def test_error_text_does_not_echo_input_values(policy):
    call = with_event(0, speaker="4111-1111-1111-1111")
    result = audit_record(record(call), policy)
    assert "4111" not in json.dumps(result.model_dump(mode="json"))


def test_oversized_line_is_reported_and_reading_continues():
    good = json.dumps(make_call()).encode()
    stream = io.BytesIO(b"x" * 5000 + b"\n\n" + good + b"\n")
    records = list(read_records(stream, max_bytes=1000))
    assert [r.call is not None for r in records] == [False, True]
