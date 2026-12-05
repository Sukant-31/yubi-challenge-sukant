"""Input and output data models. No I/O here."""

from enum import Enum
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

MAX_ID_LENGTH = 200
# Sequence numbers are quoted in reports, so they must be too short to be an identifier.
MAX_SEQ = 999_999

Scalar = str | int | float | bool | None


def is_storable_id(value: str) -> bool:
    """False for NUL or unpaired surrogates, which a database text column cannot hold."""
    return "\x00" not in value and not any("\ud800" <= ch <= "\udfff" for ch in value)


class Event(BaseModel):
    """One thing that happened during a call, as logged by the voice platform."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seq: StrictInt = Field(ge=0, le=MAX_SEQ)
    at: AwareDatetime
    kind: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    speaker: Literal["agent", "customer", "system"]
    text: str | None = None
    attributes: dict[str, Scalar] = Field(default_factory=dict)


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    call_id: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    agent_id: str = Field(min_length=1, max_length=MAX_ID_LENGTH)
    started_at: AwareDatetime
    customer_timezone: str
    # A call without events carries no evidence, so it cannot be judged.
    events: tuple[Event, ...] = Field(min_length=1)

    @field_validator("call_id")
    @classmethod
    def _storable(cls, value: str) -> str:
        if not is_storable_id(value):
            raise ValueError("call_id holds characters that cannot be stored")
        return value

    @field_validator("customer_timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except Exception as exc:  # ZoneInfo raises several unrelated types
            raise ValueError("unknown IANA timezone") from exc
        return value

    @model_validator(mode="after")
    def _consistent_timeline(self) -> "Call":
        previous = None
        for event in self.events:
            if event.at < self.started_at:
                raise ValueError(f"event seq {event.seq} is earlier than started_at")
            if previous is not None:
                if event.seq <= previous.seq:
                    raise ValueError(f"event seq {event.seq} is not strictly increasing")
                if event.at < previous.at:
                    raise ValueError(f"event seq {event.seq} goes back in time")
            previous = event
        return self


class Verdict(str, Enum):
    PASS = "PASS"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    VIOLATION = "VIOLATION"

    @property
    def rank(self) -> int:
        """Higher is worse."""
        return list(Verdict).index(self)


class Excerpt(BaseModel):
    model_config = ConfigDict(frozen=True)

    ref: str
    text: str  # always redacted


class Finding(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_id: str
    severity: str
    effect: Literal["violation", "review"]
    message: str
    # References into the call, e.g. "call:started_at" or "event:4".
    evidence: tuple[str, ...] = Field(min_length=1)
    excerpts: tuple[Excerpt, ...] = ()


class AuditResult(BaseModel):
    """Result of auditing one distinct version of one record."""

    model_config = ConfigDict(frozen=True)

    content_hash: str
    verdict: Verdict
    findings: tuple[Finding, ...] = ()
    review_reasons: tuple[str, ...] = ()
