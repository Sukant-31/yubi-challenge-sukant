"""Audit one record against a policy. Pure: same input, same output."""

from voiceaudit.domain.models import AuditResult, Finding, Verdict
from voiceaudit.domain.records import Record
from voiceaudit.engine.policy import Policy
from voiceaudit.engine.rules import evaluate_rule


def audit_record(record: Record, policy: Policy) -> AuditResult:
    """Fail closed: PASS only when the record is valid and every rule ran cleanly."""
    if record.call is None:
        reasons = record.errors or ("invalid record",)
        return AuditResult(content_hash=record.content_hash, verdict=Verdict.NEEDS_REVIEW, review_reasons=reasons)

    call = record.call
    findings: list[Finding] = []
    reasons: list[str] = []

    unknown = sorted({e.kind for e in call.events} - policy.spec.event_kinds)
    if unknown:
        reasons.append(f"unknown event kinds: {', '.join(unknown)}")

    for rule in policy.spec.rules:
        try:
            evidence = evaluate_rule(rule, call)
        except Exception as exc:  # one broken rule must not hide the others or pass the call
            reasons.append(f"rule {rule.id} failed to run: {type(exc).__name__}")
            continue
        if evidence:
            findings.append(
                Finding(rule_id=rule.id, severity=rule.severity, message=rule.description, evidence=tuple(evidence))
            )

    if findings:
        verdict = Verdict.VIOLATION
    elif reasons:
        verdict = Verdict.NEEDS_REVIEW
    else:
        verdict = Verdict.PASS
    return AuditResult(
        content_hash=record.content_hash, verdict=verdict, findings=tuple(findings), review_reasons=tuple(reasons)
    )
