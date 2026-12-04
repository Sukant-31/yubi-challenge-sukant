"""Build the machine-readable report and the human summary."""

from collections import Counter

from voiceaudit.domain.models import Verdict
from voiceaudit.engine.ledger import Ledger


def build_report(ledger: Ledger) -> dict:
    """Contains no clock times or input order, so identical input gives identical output."""
    outcomes = ledger.outcomes()
    unidentified = ledger.unidentified()
    verdicts = Counter(o.verdict for o in outcomes)
    verdicts.update(r.verdict for r in unidentified)
    findings = Counter(
        rule_id for o in outcomes for rule_id in {f.rule_id for v in o.versions for f in v.findings}
    )
    return {
        "policy": {"name": ledger.policy.spec.name, "version": ledger.policy.version},
        "summary": {
            "records_read": ledger.records_read,
            "exact_duplicates": ledger.exact_duplicates,
            "calls": len(outcomes),
            "unidentified_records": len(unidentified),
            "conflicts": sum(o.conflict for o in outcomes),
            "verdicts": {v.value: verdicts.get(v, 0) for v in Verdict},
            "calls_with_finding": {rule.id: findings.get(rule.id, 0) for rule in ledger.policy.spec.rules},
        },
        "calls": [
            {
                "call_id": o.call_id,
                "verdict": o.verdict.value,
                "conflict": o.conflict,
                "versions": [v.model_dump(mode="json") for v in o.versions],
            }
            for o in outcomes
        ],
        "unidentified": [r.model_dump(mode="json") for r in unidentified],
    }


def format_summary(report: dict) -> str:
    s = report["summary"]
    lines = [
        f"Policy {report['policy']['name']} {report['policy']['version']}",
        f"Records read: {s['records_read']}  (exact duplicates: {s['exact_duplicates']})",
        f"Calls: {s['calls']}  unidentified records: {s['unidentified_records']}  conflicts: {s['conflicts']}",
        "Verdicts: " + "  ".join(f"{k}={v}" for k, v in s["verdicts"].items()),
        "Calls with a finding, per rule:",
    ]
    lines += [f"  {rule_id:<32}{count}" for rule_id, count in s["calls_with_finding"].items()]
    return "\n".join(lines)
