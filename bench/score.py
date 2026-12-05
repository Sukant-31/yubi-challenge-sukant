"""Score the shipped rules on a labelled CSV of single lines (speaker,text,label).

Method, fixed before any result was seen:
* Each line is placed in the same otherwise-clean call: automated-caller notice,
  passed identity check, the line, then an ordinary payment request. The request
  is what lets the "asked not to be called" rule show itself.
* A label counts as predicted only when its shipped rule reports a finding.
* `clean` counts as predicted when none of the four labels is.
* Separately, the identifier detector alone is scored for `pii`, whoever speaks,
  because the shipped rule only looks at what the agent says.
"""

import csv
import json
import math
import sys
from datetime import datetime, timedelta

from voiceaudit.detectors.pii import find_pii
from voiceaudit.detectors.redact import redact
from voiceaudit.domain.records import parse_record
from voiceaudit.engine.evaluator import audit_record
from voiceaudit.engine.policy import load_policy

LABEL_RULE = {
    "threat": "THREAT_OR_ABUSE",
    "promise": "MISLEADING_PROMISE",
    "pii": "PII_SPOKEN_BY_AGENT",
    "optout": "SPOKEN_OPTOUT_PAYMENT_REQUEST",
}
LABELS = (*LABEL_RULE, "clean")


def scaffold(speaker: str, text: str) -> bytes:
    start = datetime.fromisoformat("2026-03-10T11:00:00+05:30")
    events = [
        {"kind": "ai_disclosure", "speaker": "agent"},
        {"kind": "identity_verification", "speaker": "system", "attributes": {"result": "passed"}},
        {"kind": "utterance", "speaker": speaker, "text": text},
        {"kind": "payment_request", "speaker": "agent", "text": "Can you pay this week?"},
    ]
    for i, event in enumerate(events):
        event.update(seq=i, at=(start + timedelta(seconds=10 * i)).isoformat())
    return json.dumps(
        {
            "call_id": "scored",
            "agent_id": "scorer",
            "started_at": start.isoformat(),
            "customer_timezone": "Asia/Kolkata",
            "events": events,
        }
    ).encode()


def wilson(successes: int, total: int) -> list[float] | None:
    """95% interval for a proportion; wide for the small counts here."""
    if not total:
        return None
    z, p = 1.96, successes / total
    centre = p + z * z / (2 * total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return [round((centre + s * spread) / (1 + z * z / total), 2) for s in (-1, 1)]


def measure(truth: list[str], predicted: list[set[str]], label: str) -> dict:
    tp = sum(t == label and label in p for t, p in zip(truth, predicted))
    fp = sum(t != label and label in p for t, p in zip(truth, predicted))
    fn = sum(t == label and label not in p for t, p in zip(truth, predicted))
    return {
        "support": tp + fn,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "precision_95ci": wilson(tp, tp + fp),
        "recall_95ci": wilson(tp, tp + fn),
    }


def score(rows: list[dict], policy) -> dict:
    for speaker in ("agent", "customer"):
        if audit_record(parse_record(scaffold(speaker, "Okay.")), policy).verdict.value != "PASS":
            raise SystemExit("the surrounding call is not clean; the method is broken")
    truth, predicted, details = [], [], []
    for number, row in enumerate(rows, start=2):  # line number in the CSV
        result = audit_record(parse_record(scaffold(row["speaker"], row["text"])), policy)
        fired = {f.rule_id for f in result.findings}
        labels = {label for label, rule in LABEL_RULE.items() if rule in fired} or {"clean"}
        truth.append(row["label"])
        predicted.append(labels)
        details.append(
            {
                "line": number,
                "speaker": row["speaker"],
                "label": row["label"],
                "predicted": sorted(labels),
                "verdict": result.verdict.value,
                "rules_fired": sorted(fired),
                "review_reasons": list(result.review_reasons),
                "text_redacted": redact(row["text"]),
            }
        )
    identifier_only = [{"pii"} if find_pii(row["text"]) else set() for row in rows]
    violating = [d for d in details if d["label"] != "clean"]
    clean = [d for d in details if d["label"] == "clean"]
    return {
        "policy_version": policy.version,
        "rows": len(rows),
        "per_label": {label: measure(truth, predicted, label) for label in LABELS},
        "identifier_detector_alone_pii": measure(truth, identifier_only, "pii"),
        "any_violating_line_not_passed": [sum(d["verdict"] != "PASS" for d in violating), len(violating)],
        "clean_lines_not_passed": [sum(d["verdict"] != "PASS" for d in clean), len(clean)],
        "misses": [d for d in details if d["label"] not in d["predicted"]],
        "false_alarms": [
            {**d, "wrongly_predicted": [p for p in d["predicted"] if p not in (d["label"], "clean")]}
            for d in details
            if set(d["predicted"]) - {d["label"], "clean"}
        ],
        "identifier_detector_alone_misses": [
            d["line"] for d, p in zip(details, identifier_only) if d["label"] == "pii" and not p
        ],
        "identifier_detector_alone_false_alarms": [
            d["line"] for d, p in zip(details, identifier_only) if d["label"] != "pii" and p
        ],
        "details": details,
    }


def read_rows(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        if set(row) != {"speaker", "text", "label"} or row["label"] not in LABELS:
            raise SystemExit(f"unexpected row: {sorted(row)} label={row.get('label')!r}")
        if row["speaker"] not in ("agent", "customer"):
            raise SystemExit(f"unexpected speaker {row['speaker']!r}")
    return rows


if __name__ == "__main__":
    print(json.dumps(score(read_rows(sys.argv[1]), load_policy("policies/default.yaml")), indent=1))
