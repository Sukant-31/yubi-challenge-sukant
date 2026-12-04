"""Audit one record against a policy. Pure: same input, same output."""

from voiceaudit.detectors.normalize import script_problem
from voiceaudit.detectors.redact import redact
from voiceaudit.domain.models import AuditResult, Call, Excerpt, Finding, Verdict
from voiceaudit.domain.records import Record
from voiceaudit.engine.policy import Policy
from voiceaudit.engine.rules import evaluate_rule, event_ref


def audit_record(record: Record, policy: Policy) -> AuditResult:
    """Fail closed: PASS only when the record is valid, readable and every rule ran cleanly."""
    if record.call is None:
        reasons = record.errors or ("invalid record",)
        return AuditResult(content_hash=record.content_hash, verdict=Verdict.NEEDS_REVIEW, review_reasons=reasons)

    call = record.call
    findings: list[Finding] = []
    reasons: list[str] = []

    unknown = sorted({e.kind for e in call.events} - policy.spec.event_kinds)
    if unknown:
        reasons.append(f"unknown event kinds: {redact(', '.join(unknown))}")
    reasons += _transcript_gaps(call, policy)

    for rule in policy.spec.rules:
        try:
            outcome = evaluate_rule(rule, call)
        except Exception as exc:  # one broken rule must not hide the others or pass the call
            reasons.append(f"rule {rule.id} failed to run: {type(exc).__name__}")
            continue
        reasons += [f"rule {rule.id}: {why}" for why in outcome.unresolved]
        if outcome.evidence:
            findings.append(
                Finding(
                    rule_id=rule.id,
                    severity=rule.severity,
                    effect=rule.effect,
                    message=rule.description,
                    evidence=tuple(outcome.evidence),
                    excerpts=_excerpts(call, outcome.evidence),
                )
            )

    if any(f.effect == "violation" for f in findings):
        verdict = Verdict.VIOLATION
    elif findings or reasons:
        verdict = Verdict.NEEDS_REVIEW
    else:
        verdict = Verdict.PASS
    return AuditResult(
        content_hash=record.content_hash, verdict=verdict, findings=tuple(findings), review_reasons=tuple(reasons)
    )


def _transcript_gaps(call: Call, policy: Policy) -> list[str]:
    gaps = []
    for event in call.events:
        if event.kind not in policy.spec.transcribed_kinds:
            continue
        if not (event.text or "").strip():
            gaps.append(f"{event_ref(event.seq)} has no transcript")
        elif problem := script_problem(event.text):
            gaps.append(f"{event_ref(event.seq)} transcript {problem}")
    return gaps


def _excerpts(call: Call, evidence: list[str]) -> tuple[Excerpt, ...]:
    """Redacted text of the cited events, so a reviewer sees why without seeing identifiers."""
    texts = {event_ref(e.seq): e.text for e in call.events if e.text}
    return tuple(Excerpt(ref=ref, text=redact(texts[ref])) for ref in evidence if ref in texts)
