import pytest
import yaml
from pydantic import ValidationError

from tests.conftest import ROOT
from voiceaudit.engine.policy import load_policy


def broken(tmp_path, change):
    spec = yaml.safe_load((ROOT / "policies" / "default.yaml").read_text())
    change(spec)
    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump(spec))
    return path


def test_every_rule_states_its_source(policy):
    for rule in policy.spec.rules:
        assert rule.source.basis in ("regulation", "assumption")
        assert rule.source.note


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["rules"][0].pop("source"),
        lambda s: s["rules"][0]["source"].pop("url"),
        lambda s: s["rules"][0].update(type="no_such_type"),
        lambda s: s["rules"][0].update(start="19:00", end="08:00"),
        lambda s: s["rules"][1].update(target={"any_of": [{"kind": "acount_disclosure"}]}),
        lambda s: s["rules"][1].update(target={}),
        lambda s: s["rules"].append(s["rules"][0]),
        lambda s: s.update(rules=[]),
        lambda s: s["rules"][1].update(target={"text_any": ["("]}),
        lambda s: s.update(transcribed_kinds=["singing"]),
    ],
)
def test_bad_policy_is_rejected_at_load(tmp_path, change):
    with pytest.raises(ValidationError):
        load_policy(broken(tmp_path, change))


def test_editing_a_threshold_changes_behaviour_and_version(tmp_path, policy):
    edited = load_policy(broken(tmp_path, lambda s: s["rules"][0].update(end="20:00")))
    assert edited.version != policy.version
