"""Helpers for tests that need real PostgreSQL and Redis."""

import json
import os
import subprocess
import sys
import time
import uuid
from dataclasses import replace

from tests.conftest import ROOT
from voiceaudit.domain.records import parse_record
from voiceaudit.pipeline.config import Settings
from voiceaudit.pipeline.queue import Queue
from voiceaudit.pipeline.store import Store
from voiceaudit.pipeline.worker import Worker

POLICY_PATH = str(ROOT / "policies" / "default.yaml")


def fast_settings(**changes) -> Settings:
    base = Settings(
        database_url=os.environ["DATABASE_URL"],
        redis_url=os.environ["REDIS_URL"],
        policy_path=POLICY_PATH,
        stream=f"test:{uuid.uuid4().hex}",
        reclaim_idle_ms=600,
        audit_timeout_s=0.4,
        republish_grace_s=0.5,
    )
    return replace(base, **changes)


class Stack:
    def __init__(self, settings, policy):
        self.settings, self.policy = settings, policy
        self.store = Store(settings.database_url)
        self.store.init_schema()
        with self.store.pool.connection() as conn:
            conn.execute("TRUNCATE records")
        self.queue = Queue(settings, "tester")
        self.queue.ensure_group()
        self.processes = []

    def send(self, *calls, publish=True):
        records = [parse_record(c if isinstance(c, bytes) else json.dumps(c).encode()) for c in calls]
        ids, duplicates = self.store.ingest(records, self.policy)
        if publish:
            self.queue.publish(ids)
            self.store.mark_published(ids)
        return ids, duplicates

    def worker(self, name="w", **kwargs) -> Worker:
        return Worker(self.settings, self.policy, self.store, Queue(self.settings, name), **kwargs)

    def spawn(self, behaviour="normal"):
        """A real worker process, which can really die."""
        env = {**os.environ, "STREAM": self.settings.stream, "POLICY_PATH": POLICY_PATH,
               "RECLAIM_IDLE_MS": str(self.settings.reclaim_idle_ms),
               "AUDIT_TIMEOUT_S": str(self.settings.audit_timeout_s),
               "REPUBLISH_GRACE_S": str(self.settings.republish_grace_s),
               "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT}"}
        process = subprocess.Popen(
            [sys.executable, "-m", "tests.integration.faulty_worker", behaviour],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.processes.append(process)
        return process

    def pending(self):
        return self.store.pending_count(self.policy.version)

    def rows(self, columns="call_key, result, attempts, duplicates"):
        with self.store.pool.connection() as conn:
            return conn.execute(f"SELECT {columns} FROM records ORDER BY id").fetchall()

    def drain(self, worker, timeout=30):
        deadline = time.monotonic() + timeout
        while self.pending():
            assert time.monotonic() < deadline, f"{self.pending()} records still pending"
            worker.sweep()
            worker.step(block_ms=100)

    def close(self):
        for process in self.processes:
            process.kill()
            process.wait()
        self.queue.client.delete(self.settings.stream)
        self.store.close()
