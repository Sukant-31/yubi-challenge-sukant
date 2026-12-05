"""Pipeline invariants against real PostgreSQL and Redis."""

import io
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.conftest import AGENT, AI, DISCLOSE, PASSED, ROOT, make_call

if not (os.environ.get("DATABASE_URL") and os.environ.get("REDIS_URL")):
    if os.environ.get("REQUIRE_SERVICES"):
        raise RuntimeError("services required but DATABASE_URL / REDIS_URL are not set")
    pytest.skip("needs PostgreSQL and Redis: run `make test`", allow_module_level=True)

from fastapi.testclient import TestClient

from tests.integration.services import Stack, fast_settings
from voiceaudit.api.app import create_app
from voiceaudit.domain.records import read_records
from voiceaudit.engine.evaluator import audit_record
from voiceaudit.engine.ledger import Ledger
from voiceaudit.report import build_report
from voiceaudit.synth.generator import generate


@pytest.fixture
def stack(policy):
    stack = Stack(fast_settings(), policy)
    yield stack
    stack.close()


def wait_until(condition, timeout=30, message="condition not reached"):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, message
        time.sleep(0.05)


def body(lines):
    return ("\n".join(lines) + "\n").encode()


def offline_report(policy, lines):
    ledger = Ledger(policy)
    for record in read_records(io.BytesIO(body(lines))):
        ledger.add(record)
    return build_report(ledger)


def stored_report(stack):
    ledger, pending_calls, pending = stack.store.load(stack.policy)
    assert (pending_calls, pending) == ([], 0)
    return build_report(ledger)


def test_api_to_workers_gives_the_same_report_as_the_offline_audit(stack, policy):
    lines, _ = generate(count=200, seed=11)
    stack.spawn(), stack.spawn()
    with TestClient(create_app(stack.settings)) as client:
        response = client.post("/calls", content=body(lines))
        assert response.status_code == 202 and response.json()["received"] == len(lines)
        wait_until(lambda: client.get("/pending").json()["pending_records"] == 0)
        report = client.get("/report").json()
    assert report.pop("pending_records") == 0 and report.pop("pending_calls") == []
    assert report == offline_report(policy, lines)


def test_posting_the_same_batch_concurrently_stores_each_version_once(stack, policy):
    lines, _ = generate(count=150, seed=12)
    copies = 6
    with TestClient(create_app(stack.settings)) as client:
        def post(i):
            shuffled = random.Random(i).sample(lines, len(lines))
            return client.post("/calls", content=body(shuffled)).status_code

        with ThreadPoolExecutor(copies) as pool:
            assert list(pool.map(post, range(copies))) == [202] * copies
    stack.drain(stack.worker())
    expected = offline_report(policy, lines * copies)
    assert stored_report(stack) == expected


def test_redelivered_message_does_not_audit_twice(stack):
    ids, _ = stack.send(make_call())
    stack.queue.publish(ids * 5)
    calls = []

    def counting(record, policy):
        calls.append(record.content_hash)
        return audit_record(record, policy)

    worker = stack.worker(audit=counting)
    while stack.queue.outstanding():
        worker.step(block_ms=100)
    assert len(calls) == 1 and len(stack.rows()) == 1


def test_a_late_second_writer_changes_nothing(stack):
    (record_id,), _ = stack.send(make_call(AI, PASSED, DISCLOSE))
    stack.drain(stack.worker())
    before = stack.rows()
    from voiceaudit.domain.models import AuditResult, Verdict

    assert stack.store.finish(record_id, AuditResult(content_hash="x", verdict=Verdict.VIOLATION)) is False
    assert stack.rows() == before


def test_same_call_id_different_content_is_stored_and_flagged(stack):
    stack.send(make_call(AI, PASSED, DISCLOSE))
    stack.drain(stack.worker())
    stack.send(make_call(AGENT))  # arrives after the first was already decided
    stack.drain(stack.worker())
    with TestClient(create_app(stack.settings)) as client:
        call = client.get("/calls/c1").json()
    assert call["conflict"] is True and call["verdict"] == "NEEDS_REVIEW" and len(call["versions"]) == 2


def test_workers_killed_mid_run_lose_nothing_and_duplicate_nothing(stack, policy):
    lines, _ = generate(count=250, seed=13)
    stack.send(*[line.encode() for line in lines])
    total = stack.pending()
    kills = 0
    victims = [stack.spawn("slow"), stack.spawn("slow")]
    for _ in range(3):
        before = stack.pending()
        wait_until(lambda: stack.pending() < before - 10, message="no progress")
        victim = victims.pop(0)
        assert stack.pending() > 0, "work finished before the kill; test proves nothing"
        victim.kill()  # SIGKILL
        victim.wait()
        kills += 1
        victims.append(stack.spawn("slow"))
    wait_until(lambda: stack.pending() == 0, timeout=60)
    assert kills == 3 and total > 100
    assert stored_report(stack) == offline_report(policy, lines)


def test_call_that_keeps_crashing_workers_ends_as_needs_review(stack):
    stack.send(make_call(call_id="poison-1"), make_call(call_id="fine-1"), make_call(call_id="fine-2"))
    crashes = 0

    def keep_a_worker_alive():
        nonlocal crashes
        if not stack.processes or stack.processes[-1].poll() is not None:
            crashes += bool(stack.processes)
            stack.spawn("crash_on_poison")  # stands in for the container restart policy
        return stack.pending() == 0

    wait_until(keep_a_worker_alive, timeout=60)
    rows = {key: (json.loads(result), attempts) for key, result, attempts, _ in stack.rows()}
    poisoned, attempts = rows["poison-1"]
    assert poisoned["verdict"] == "NEEDS_REVIEW"
    assert "did not finish after 3 attempts" in poisoned["review_reasons"][0]
    assert (crashes, attempts) == (3, 4)  # three real deaths, the fourth claim gives up
    assert all(rows[k][0]["verdict"] == "PASS" and rows[k][1] == 1 for k in ("fine-1", "fine-2"))


@pytest.mark.parametrize("failure", ["raises", "hangs"])
def test_audit_that_raises_or_hangs_ends_as_needs_review(stack, failure):
    stack.send(make_call(call_id="bad"), make_call(call_id="good"))
    tries = []

    def broken(record, policy):
        if record.call_id != "bad":
            return audit_record(record, policy)
        tries.append(1)
        if failure == "hangs":
            time.sleep(60)
        raise MemoryError

    started = time.monotonic()
    stack.drain(stack.worker(audit=broken))
    results = {key: json.loads(result)["verdict"] for key, result, _, _ in stack.rows()}
    assert results == {"bad": "NEEDS_REVIEW", "good": "PASS"}
    assert len(tries) == stack.settings.max_attempts
    assert time.monotonic() - started < 30


def test_accepted_calls_survive_a_queue_that_is_unreachable(stack):
    dead = fast_settings(redis_url="redis://127.0.0.1:1/0", stream=stack.settings.stream)
    with TestClient(create_app(dead)) as client:
        assert client.post("/calls", content=body([json.dumps(make_call())])).status_code == 202
        assert client.get("/calls/c1").json()["status"] == "pending"
    assert stack.queue.outstanding() == 0
    time.sleep(stack.settings.republish_grace_s)
    stack.drain(stack.worker())
    assert json.loads(stack.rows()[0][1])["verdict"] == "PASS"


def test_losing_the_whole_queue_loses_no_call(stack):
    stack.send(make_call(call_id="a"), make_call(call_id="b"))
    stack.queue.client.delete(stack.settings.stream)  # as if Redis came back empty
    stack.queue.ensure_group()
    time.sleep(stack.settings.republish_grace_s)
    stack.drain(stack.worker())
    assert [json.loads(r[1])["verdict"] for r in stack.rows()] == ["PASS", "PASS"]


def test_pending_call_is_never_reported_as_passed(stack):
    stack.send(make_call())
    with TestClient(create_app(stack.settings)) as client:
        assert client.get("/calls/c1").json() == {"call_id": "c1", "status": "pending"}
        report = client.get("/report").json()
    assert report["calls"] == [] and report["pending_calls"] == ["c1"]


def test_raw_input_is_dropped_once_audited_and_never_stored_for_invalid_records(stack):
    card = "4111111111111111"
    stack.send(make_call(("utterance", "agent", {}, f"card {card}")), b'{"call_id": "z", "pan": "' + card.encode() + b'"}')
    stack.drain(stack.worker())
    for raw, result, finished_at, created_at in stack.rows("raw, result, finished_at, created_at"):
        assert raw is None and card not in result
        assert finished_at >= created_at


@pytest.mark.parametrize("call_id", ["a\x00b", "a\ud800b"], ids=["nul", "surrogate"])
def test_call_id_the_database_cannot_hold_is_reviewed_not_a_server_error(stack, call_id):
    with TestClient(create_app(stack.settings)) as client:
        response = client.post("/calls", content=body([json.dumps(make_call(call_id=call_id))]))
        assert response.status_code == 202
        report = client.get("/report").json()
    assert report["summary"]["unidentified_records"] == 1
    assert report["summary"]["verdicts"]["NEEDS_REVIEW"] == 1


def test_api_rejects_empty_body_and_unknown_call(stack):
    with TestClient(create_app(stack.settings)) as client:
        assert client.post("/calls", content=b"\n\n").status_code == 400
        assert client.get("/calls/nobody").status_code == 404
