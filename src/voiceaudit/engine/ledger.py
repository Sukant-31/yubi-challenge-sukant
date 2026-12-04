"""Collects results per call_id: deduplicates redeliveries and exposes conflicts.

* Same call_id, same content      -> audited once, counted as a duplicate.
* Same call_id, different content -> every version is audited and kept; the call
  is marked as a conflict and can never be PASS.
The outcome does not depend on the order in which records arrive.
"""

from dataclasses import dataclass

from voiceaudit.domain.models import AuditResult, Verdict
from voiceaudit.domain.records import Record
from voiceaudit.engine.evaluator import audit_record
from voiceaudit.engine.policy import Policy


@dataclass(frozen=True)
class CallOutcome:
    call_id: str
    verdict: Verdict
    conflict: bool
    versions: tuple[AuditResult, ...]


class Ledger:
    def __init__(self, policy: Policy):
        self.policy = policy
        self.records_read = 0
        self.exact_duplicates = 0
        self._calls: dict[str, dict[str, AuditResult]] = {}
        self._unidentified: dict[str, AuditResult] = {}

    def add(self, record: Record) -> None:
        self.records_read += 1
        bucket = self._bucket(record.call_id)
        if record.content_hash in bucket:
            self.exact_duplicates += 1
            return
        bucket[record.content_hash] = audit_record(record, self.policy)

    def restore(self, call_id: str | None, result: AuditResult, duplicates: int) -> None:
        """Load one already-audited distinct version, received `1 + duplicates` times."""
        self.records_read += 1 + duplicates
        self.exact_duplicates += duplicates
        self._bucket(call_id)[result.content_hash] = result

    def _bucket(self, call_id: str | None) -> dict[str, AuditResult]:
        return self._unidentified if call_id is None else self._calls.setdefault(call_id, {})

    def outcomes(self) -> list[CallOutcome]:
        outcomes = []
        for call_id in sorted(self._calls):
            versions = tuple(self._calls[call_id][h] for h in sorted(self._calls[call_id]))
            verdict = max((v.verdict for v in versions), key=lambda v: v.rank)
            conflict = len(versions) > 1
            if conflict and verdict is Verdict.PASS:
                verdict = Verdict.NEEDS_REVIEW
            outcomes.append(CallOutcome(call_id, verdict, conflict, versions))
        return outcomes

    def unidentified(self) -> list[AuditResult]:
        return [self._unidentified[h] for h in sorted(self._unidentified)]
