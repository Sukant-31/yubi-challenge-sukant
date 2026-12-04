"""Audit queued records.

Delivery is at-least-once; the stored result is exactly-once:
  1. count the attempt in the database   (survives a crash)
  2. audit
  3. store the verdict only if none exists
  4. only then acknowledge the message
A record that never finishes is given up as NEEDS_REVIEW after max_attempts.
"""

import logging
import os
import signal
import socket
import threading
import time

import psycopg
import redis
from psycopg_pool import PoolTimeout

from voiceaudit.domain.models import AuditResult, Verdict
from voiceaudit.domain.records import parse_record
from voiceaudit.engine.evaluator import audit_record
from voiceaudit.engine.policy import Policy, load_policy
from voiceaudit.pipeline.config import Settings
from voiceaudit.pipeline.queue import Queue
from voiceaudit.pipeline.store import Store

log = logging.getLogger("voiceaudit.worker")


class AuditTimeout(BaseException):
    """BaseException, so the per-rule error handling cannot swallow it."""


def _on_alarm(signum, frame):
    raise AuditTimeout


def _review(content_hash: str, reason: str) -> AuditResult:
    return AuditResult(content_hash=content_hash, verdict=Verdict.NEEDS_REVIEW, review_reasons=(reason,))


class Worker:
    def __init__(self, settings: Settings, policy: Policy, store: Store, queue: Queue, audit=audit_record):
        self.settings, self.policy, self.store, self.queue = settings, policy, store, queue
        self.audit = audit  # replaceable, so tests can make real processes crash
        self.stopping = threading.Event()

    def handle(self, message_id: str, record_id: int) -> None:
        claimed = self.store.claim(record_id)
        if claimed is not None:
            attempts, raw, content_hash, policy_version = claimed
            if attempts > self.settings.max_attempts:
                result = _review(content_hash, f"audit did not finish after {self.settings.max_attempts} attempts")
            elif policy_version != self.policy.version:
                result = _review(content_hash, "accepted under a different policy version than the worker runs")
            else:
                result = self._audit_with_deadline(bytes(raw))
            self.store.finish(record_id, result)
        self.queue.done(message_id)

    def _audit_with_deadline(self, raw: bytes) -> AuditResult:
        # SIGALRM only works on the main thread; elsewhere the reclaim limit still applies.
        timed = threading.current_thread() is threading.main_thread()
        if timed:
            signal.signal(signal.SIGALRM, _on_alarm)
            signal.setitimer(signal.ITIMER_REAL, self.settings.audit_timeout_s)
        try:
            return self.audit(parse_record(raw), self.policy)
        finally:
            if timed:
                signal.setitimer(signal.ITIMER_REAL, 0)

    def step(self, block_ms: int = 500) -> int:
        """Handle one batch, stale messages first. Returns how many were delivered."""
        size = self.settings.batch_size
        messages = self.queue.take_over_stale(self.settings.reclaim_idle_ms, size)
        if not messages:
            messages = self.queue.read_new(size, block_ms)
        for message_id, record_id in messages:
            if self.stopping.is_set():
                break
            try:
                self.handle(message_id, record_id)
            except (Exception, AuditTimeout) as exc:
                # Not acknowledged: it will be taken over and retried. The message
                # text is left out of the log because it may quote call content.
                log.error("record %s failed: %s", record_id, type(exc).__name__)
        return len(messages)

    def sweep(self) -> int:
        count = self.store.republish(
            self.queue.publish, self.settings.republish_grace_s, self.queue.outstanding() == 0
        )
        if count:
            log.warning("re-queued %d records whose message was missing", count)
        return count

    def run(self) -> None:
        next_sweep = 0.0
        ready = False
        while not self.stopping.is_set():
            try:
                if not ready:
                    self.store.init_schema()
                    self.queue.ensure_group()
                    ready = True
                if time.monotonic() >= next_sweep:
                    self.sweep()
                    next_sweep = time.monotonic() + self.settings.republish_grace_s / 3
                self.step()
            except (redis.RedisError, psycopg.Error, PoolTimeout) as exc:
                log.error("backing off, dependency unavailable: %s", type(exc).__name__)
                ready = False  # the stream group may be gone after a Redis restart
                self.stopping.wait(1.0)


def main(settings: Settings, audit=audit_record) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    name = f"{socket.gethostname()}-{os.getpid()}"
    worker = Worker(
        settings, load_policy(settings.policy_path), Store(settings.database_url, 2), Queue(settings, name), audit
    )
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: worker.stopping.set())
    log.info("worker %s started, policy %s", name, worker.policy.version)
    try:
        worker.run()
    finally:
        worker.store.close()
