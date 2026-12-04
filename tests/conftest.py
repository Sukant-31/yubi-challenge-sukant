import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from voiceaudit.domain.records import parse_record
from voiceaudit.engine.policy import load_policy

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def policy():
    return load_policy(ROOT / "policies" / "default.yaml")


def make_call(*events, call_id="c1", start="2026-03-10T11:00:00+05:30", zone="Asia/Kolkata", step=10):
    """Events are (kind, speaker) or (kind, speaker, attributes)."""
    begin = datetime.fromisoformat(start)
    built = []
    for i, (kind, speaker, *rest) in enumerate(events or [("utterance", "agent")]):
        built.append(
            {
                "seq": i,
                "at": (begin + timedelta(seconds=i * step)).isoformat(),
                "kind": kind,
                "speaker": speaker,
                "attributes": rest[0] if rest else {},
            }
        )
    return {"call_id": call_id, "agent_id": "a1", "started_at": start, "customer_timezone": zone, "events": built}


def record(data):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    return parse_record(raw)


PASSED = ("identity_verification", "system", {"result": "passed"})
FAILED = ("identity_verification", "system", {"result": "failed"})
DISCLOSE = ("account_disclosure", "agent")
PAY = ("payment_request", "agent")
OPT_OUT = ("opt_out", "customer")
AGENT = ("utterance", "agent")
CUSTOMER = ("utterance", "customer")
