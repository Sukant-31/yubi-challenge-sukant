"""Settings from environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    policy_path: str = "policies/default.yaml"
    stream: str = "audit:records"
    group: str = "auditors"
    max_attempts: int = 3  # processing attempts before a record is given up as NEEDS_REVIEW
    reclaim_idle_ms: int = 10_000  # silence after which another worker takes a message over
    audit_timeout_s: float = 5.0  # must stay below reclaim_idle_ms
    republish_grace_s: float = 15.0
    batch_size: int = 10

    def __post_init__(self):
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.audit_timeout_s * 1000 >= self.reclaim_idle_ms:
            raise ValueError("audit_timeout_s must be shorter than reclaim_idle_ms")


def from_env(env=os.environ) -> Settings:
    """DATABASE_URL and REDIS_URL are required; the rest override the defaults above."""
    defaults = Settings.__dataclass_fields__
    values = {"database_url": env["DATABASE_URL"], "redis_url": env["REDIS_URL"]}
    for name, spec in defaults.items():
        key = name.upper()
        if name not in values and key in env:
            values[name] = spec.type(env[key])
    return Settings(**values)
