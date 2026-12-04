import json

from tests.conftest import ROOT, make_call
from voiceaudit.cli import main

POLICY = str(ROOT / "policies" / "default.yaml")


def test_audit_writes_report(tmp_path, capsys):
    source = tmp_path / "calls.jsonl"
    source.write_text(json.dumps(make_call()) + "\n")
    assert main(["audit", "--input", str(source), "--policy", POLICY]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["verdicts"]["PASS"] == 1


def test_empty_input_is_an_error_not_a_clean_audit(tmp_path, capsys):
    source = tmp_path / "empty.jsonl"
    source.write_text("\n\n")
    assert main(["audit", "--input", str(source), "--policy", POLICY]) == 2
    assert capsys.readouterr().out == ""


def test_committed_sample_matches_its_labels(tmp_path, capsys):
    assert main(["audit", "--input", str(ROOT / "data" / "sample.jsonl"), "--policy", POLICY]) == 0
    report = json.loads(capsys.readouterr().out)
    labels = json.loads((ROOT / "data" / "sample.labels.json").read_text())
    assert {c["call_id"]: c["verdict"] for c in report["calls"]} == {
        k: v["verdict"] for k, v in labels["calls"].items()
    }
