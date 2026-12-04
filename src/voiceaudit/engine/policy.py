"""Policy file loading. A bad policy file stops the program at start-up."""

import hashlib
from datetime import time
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from voiceaudit.domain.models import Event, Scalar


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Matcher(Strict):
    kind: str | None = None
    speaker: str | None = None
    attributes: dict[str, Scalar] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _not_empty(self) -> "Matcher":
        if self.kind is None and self.speaker is None and not self.attributes:
            raise ValueError("a matcher needs at least one condition")
        return self

    def matches(self, event: Event) -> bool:
        if self.kind is not None and event.kind != self.kind:
            return False
        if self.speaker is not None and event.speaker != self.speaker:
            return False
        for key, wanted in self.attributes.items():
            actual = event.attributes.get(key)
            # type check: in Python True == 1, which we do not want here
            if type(actual) is not type(wanted) or actual != wanted:
                return False
        return True


class Source(Strict):
    """Where a threshold comes from. Required for every rule."""

    basis: Literal["regulation", "assumption"]
    note: str = Field(min_length=1)
    url: str | None = None

    @model_validator(mode="after")
    def _regulation_needs_link(self) -> "Source":
        if self.basis == "regulation" and not self.url:
            raise ValueError("a regulation source needs a url")
        return self


class RuleBase(Strict):
    id: str = Field(min_length=1)
    severity: Literal["low", "medium", "high", "critical"]
    description: str = Field(min_length=1)
    source: Source


class TimeWindowRule(RuleBase):
    """The call start and every matching event must fall inside a local-time window.

    Without `match`, every event of the call is checked.
    """

    type: Literal["time_window"]
    match: Matcher | None = None
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def _ordered(self) -> "TimeWindowRule":
        if time.fromisoformat(self.start) >= time.fromisoformat(self.end):
            raise ValueError("start must be before end")
        return self


class MustPrecedeRule(RuleBase):
    """A target event is allowed only while a required earlier event is in force."""

    type: Literal["must_precede"]
    target: Matcher
    requires: Matcher
    revoked_by: Matcher | None = None


class NeverAfterRule(RuleBase):
    """After a trigger event, at most `allowed` forbidden events may follow."""

    type: Literal["never_after"]
    trigger: Matcher
    forbidden: Matcher
    allowed: int = Field(default=0, ge=0)


Rule = Annotated[TimeWindowRule | MustPrecedeRule | NeverAfterRule, Field(discriminator="type")]


class PolicyFile(Strict):
    name: str
    version: str
    # Event kinds the rules understand. Anything else sends the call to review,
    # so a misspelled kind in the platform log cannot silently pass.
    event_kinds: frozenset[str] = Field(min_length=1)
    rules: tuple[Rule, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _coherent(self) -> "PolicyFile":
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("rule ids must be unique")
        for rule in self.rules:
            for name in ("match", "target", "requires", "revoked_by", "trigger", "forbidden"):
                matcher = getattr(rule, name, None)
                if matcher and matcher.kind and matcher.kind not in self.event_kinds:
                    raise ValueError(f"rule {rule.id} uses unlisted event kind {matcher.kind!r}")
        return self


class Policy(Strict):
    spec: PolicyFile
    version: str  # declared version plus a hash of the file, so any edit shows


def load_policy(path: str | Path) -> Policy:
    raw = Path(path).read_bytes()
    spec = PolicyFile.model_validate(yaml.safe_load(raw))
    return Policy(spec=spec, version=f"{spec.version}+{hashlib.sha256(raw).hexdigest()[:12]}")
