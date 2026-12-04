"""A real worker process whose audit step misbehaves on request. Test use only."""

import os
import sys
import time

from voiceaudit.engine.evaluator import audit_record
from voiceaudit.pipeline.config import from_env
from voiceaudit.pipeline.worker import main


def crash_on_poison(record, policy):
    if record.call_id.startswith("poison"):
        os._exit(70)  # like a segfault or the out-of-memory killer: no cleanup at all
    return audit_record(record, policy)


def slow(record, policy):
    time.sleep(0.02)  # widen the window in which a kill lands mid-audit
    return audit_record(record, policy)


BEHAVIOURS = {"normal": audit_record, "crash_on_poison": crash_on_poison, "slow": slow}

if __name__ == "__main__":
    main(from_env(), audit=BEHAVIOURS[sys.argv[1]])
