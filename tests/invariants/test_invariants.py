import json
import random

import pytest

from tests.conftest import AGENT, AI, DISCLOSE, PASSED, make_call, record
from voiceaudit.domain.models import Verdict
from voiceaudit.domain.records import parse_record
from voiceaudit.engine.ledger import Ledger
from voiceaudit.report import build_report
from voiceaudit.synth.generator import generate

SEEDS = [1, 7, 1234, 98765]


def ledger_for(policy, lines):
    ledger = Ledger(policy)
    for line in lines:
        ledger.add(parse_record(line.encode()))
    return ledger


def test_redelivery_is_audited_once(policy):
    call = make_call(DISCLOSE)
    reordered = json.dumps(dict(reversed(list(call.items()))), indent=None, separators=(", ", " : "))
    ledger = ledger_for(policy, [json.dumps(call), reordered, json.dumps(call)])
    (outcome,) = ledger.outcomes()
    assert (len(outcome.versions), outcome.conflict, ledger.exact_duplicates) == (1, False, 2)


@pytest.mark.parametrize("reverse", [False, True])
def test_same_id_different_content_is_a_conflict_and_nothing_is_overwritten(policy, reverse):
    clean = make_call(AI, PASSED, DISCLOSE)
    dirty = make_call(DISCLOSE)
    lines = [json.dumps(clean), json.dumps(dirty)]
    (outcome,) = ledger_for(policy, lines[::-1] if reverse else lines).outcomes()
    assert outcome.conflict
    assert outcome.verdict is Verdict.VIOLATION
    assert sorted(v.verdict.value for v in outcome.versions) == ["PASS", "VIOLATION"]


def test_conflict_between_two_clean_versions_cannot_pass(policy):
    lines = [json.dumps(make_call(AGENT)), json.dumps(make_call(AGENT, AGENT))]
    (outcome,) = ledger_for(policy, lines).outcomes()
    assert outcome.conflict and outcome.verdict is Verdict.NEEDS_REVIEW


def test_invalid_resend_of_a_known_call_is_also_a_conflict(policy):
    good = make_call(AGENT)
    bad = {**good, "customer_timezone": "Mars/Olympus"}
    (outcome,) = ledger_for(policy, [json.dumps(good), json.dumps(bad)]).outcomes()
    assert outcome.conflict and outcome.verdict is Verdict.NEEDS_REVIEW


@pytest.mark.parametrize("seed", SEEDS)
def test_every_record_is_accounted_for(policy, seed):
    lines, _ = generate(count=500, seed=seed)
    ledger = ledger_for(policy, lines)
    versions = sum(len(o.versions) for o in ledger.outcomes()) + len(ledger.unidentified())
    assert ledger.records_read == len(lines) == versions + ledger.exact_duplicates


@pytest.mark.parametrize("seed", SEEDS)
def test_report_does_not_depend_on_input_order(policy, seed):
    lines, _ = generate(count=300, seed=seed)
    shuffled = lines[:]
    random.Random(seed + 1).shuffle(shuffled)
    first = json.dumps(build_report(ledger_for(policy, lines)))
    assert first == json.dumps(build_report(ledger_for(policy, shuffled)))


@pytest.mark.parametrize("seed", SEEDS)
def test_every_finding_cites_something_that_exists_in_the_call(policy, seed):
    lines, _ = generate(count=300, seed=seed)
    refs = {}
    for line in lines:
        parsed = parse_record(line.encode())
        if parsed.call:
            refs[parsed.content_hash] = {"call:started_at"} | {f"event:{e.seq}" for e in parsed.call.events}
    for outcome in ledger_for(policy, lines).outcomes():
        for version in outcome.versions:
            for finding in version.findings:
                assert finding.evidence and set(finding.evidence) <= refs[version.content_hash]


@pytest.mark.parametrize("seed", range(20))
def test_engine_agrees_with_what_the_generator_injected(policy, seed):
    lines, labels = generate(count=300, seed=seed)
    ledger = ledger_for(policy, lines)
    actual = {
        o.call_id: {
            "verdict": o.verdict.value,
            "rules": sorted({f.rule_id for v in o.versions for f in v.findings}),
            "conflict": o.conflict,
        }
        for o in ledger.outcomes()
    }
    assert actual == labels["calls"]
    assert ledger.exact_duplicates == labels["exact_duplicates"]
    assert len(ledger.unidentified()) == labels["unidentified_records"]
