"""PostgreSQL is the source of truth: what was accepted and what was decided.

One row per distinct version of a call under one policy version. The unique key
is what makes redelivery, retries and concurrent workers harmless.
"""

import json
from collections import Counter

from psycopg_pool import ConnectionPool

from voiceaudit.domain.models import AuditResult
from voiceaudit.domain.records import Record
from voiceaudit.engine.evaluator import audit_record
from voiceaudit.engine.ledger import Ledger
from voiceaudit.engine.policy import Policy

# call_key is the call_id, or '' for records without a readable one (a real
# call_id is never empty). result is JSON kept as text because jsonb rejects some
# characters that can occur in input.
SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id             bigserial PRIMARY KEY,
    call_key       text        NOT NULL,
    content_hash   text        NOT NULL,
    policy_version text        NOT NULL,
    raw            bytea,
    result         text,
    attempts       integer     NOT NULL DEFAULT 0,
    duplicates     integer     NOT NULL DEFAULT 0,
    created_at     timestamptz NOT NULL DEFAULT now(),
    published_at   timestamptz,
    finished_at    timestamptz,
    UNIQUE (call_key, content_hash, policy_version),
    CHECK (result IS NOT NULL OR raw IS NOT NULL),
    CHECK (result IS NULL OR raw IS NULL)
);
ALTER TABLE records ADD COLUMN IF NOT EXISTS finished_at timestamptz;
CREATE INDEX IF NOT EXISTS records_pending ON records (created_at) WHERE result IS NULL;
"""
_SCHEMA_LOCK = 724_001  # serialises concurrent start-up of API and workers

_INSERT = """
INSERT INTO records (call_key, content_hash, policy_version, raw, result, duplicates, finished_at)
VALUES (%s, %s, %s, %s, %s, %s, CASE WHEN %s THEN clock_timestamp() END)
ON CONFLICT (call_key, content_hash, policy_version)
DO UPDATE SET duplicates = records.duplicates + EXCLUDED.duplicates + 1
RETURNING id, (xmax = 0) AS inserted, result IS NULL AS pending
"""


def _encode(result: AuditResult) -> str:
    return json.dumps(result.model_dump(mode="json"))  # ASCII-escaped, so always storable


def _decode(text: str) -> AuditResult:
    return AuditResult.model_validate_json(text)


class Store:
    def __init__(self, url: str, max_size: int = 10):
        self.pool = ConnectionPool(
            url, min_size=1, max_size=max_size, timeout=10, check=ConnectionPool.check_connection, open=True
        )

    def close(self) -> None:
        self.pool.close()

    def init_schema(self) -> None:
        with self.pool.connection() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))
            conn.execute(SCHEMA)

    def ingest(self, records: list[Record], policy: Policy) -> tuple[list[int], int]:
        """Accept a batch atomically. Returns (ids that need auditing, duplicate count)."""
        distinct: dict[tuple[str, str], Record] = {}
        times_seen: Counter = Counter()
        for record in records:
            key = (record.call_id or "", record.content_hash)
            distinct.setdefault(key, record)
            times_seen[key] += 1

        to_publish, new = [], 0
        with self.pool.connection() as conn:  # one transaction
            # Sorted, so concurrent batches lock rows in the same order and cannot deadlock.
            for key in sorted(distinct):
                record = distinct[key]
                # An invalid record needs no rules, so it is decided on the spot
                # and its raw bytes are never stored.
                result = None if record.call else _encode(audit_record(record, policy))
                row = conn.execute(
                    _INSERT,
                    (*key, policy.version, record.raw if record.call else None, result, times_seen[key] - 1,
                     result is not None),
                ).fetchone()
                record_id, inserted, pending = row
                new += inserted
                if inserted and pending:
                    to_publish.append(record_id)
        return to_publish, len(records) - new

    def claim(self, record_id: int):
        """Count an attempt *before* doing the work, so a crash is still counted.

        Returns (attempts, raw, content_hash, policy_version), or None if the
        record is already decided or unknown.
        """
        with self.pool.connection() as conn:
            return conn.execute(
                "UPDATE records SET attempts = attempts + 1 WHERE id = %s AND result IS NULL "
                "RETURNING attempts, raw, content_hash, policy_version",
                (record_id,),
            ).fetchone()

    def finish(self, record_id: int, result: AuditResult) -> bool:
        """Store the verdict once. A later writer changes nothing. Drops the raw input."""
        with self.pool.connection() as conn:
            cursor = conn.execute(
                "UPDATE records SET result = %s, raw = NULL, finished_at = clock_timestamp() "
                "WHERE id = %s AND result IS NULL",
                (_encode(result), record_id),
            )
            return cursor.rowcount == 1

    def republish(self, publish, grace_s: float, queue_is_empty: bool, limit: int = 1000) -> int:
        """Re-queue records whose message never arrived or was lost."""
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT id FROM records WHERE result IS NULL "
                "AND coalesce(published_at, created_at) < now() - make_interval(secs => %s) "
                "AND (published_at IS NULL OR %s) "
                "ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED",
                (grace_s, queue_is_empty, limit),
            ).fetchall()
            ids = [row[0] for row in rows]
            if ids:
                publish(ids)
                self._mark_published(conn, ids)
            return len(ids)

    def mark_published(self, ids: list[int]) -> None:
        with self.pool.connection() as conn:
            self._mark_published(conn, ids)

    @staticmethod
    def _mark_published(conn, ids) -> None:
        conn.execute("UPDATE records SET published_at = now() WHERE id = ANY(%s)", (ids,))

    def pending_count(self, policy_version: str) -> int:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT count(*) FROM records WHERE result IS NULL AND policy_version = %s", (policy_version,)
            ).fetchone()[0]

    def load(self, policy: Policy, call_id: str | None = None) -> tuple[Ledger, list[str], int]:
        """Rebuild a ledger from stored results.

        Calls with any version still waiting are left out of the ledger and
        listed separately: an unfinished call has no verdict yet.
        Returns (ledger, pending call ids, pending record count).
        """
        query = "SELECT call_key, result, duplicates FROM records WHERE policy_version = %s"
        params = [policy.version]
        if call_id is not None:
            query += " AND call_key = %s"
            params.append(call_id)
        with self.pool.connection() as conn:
            rows = conn.execute(query, params).fetchall()  # one statement, one snapshot
        waiting = [key for key, result, _ in rows if result is None]
        waiting_calls = set(waiting) - {""}
        ledger = Ledger(policy)
        for key, result, duplicates in rows:
            if result is not None and key not in waiting_calls:
                ledger.restore(key or None, _decode(result), duplicates)
        return ledger, sorted(waiting_calls), len(waiting)
