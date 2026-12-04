"""Policy file loading. A bad policy file stops the program at start-up."""

import hashlib
import re
from datetime import time
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from voiceaudit.detectors.normalize import match_view
from voiceaudit.detectors.pii import find_pii
from voiceaudit.domain.models import Event, Scalar


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Matcher(Strict):
    """Conditions on one event. All given conditions must hold."""

    kind: str | None = None
    speaker: str | None = None
    attributes: dict[str, Scalar] = Field(default_factory=dict)
    text_any: tuple[str, ...] = ()  # regular expressions; at least one must be found
    pii: tuple[Literal["card", "aadhaar", "pan"], ...] = ()  # at least one must be found
    any_of: tuple["Matcher", ...] = ()  # at least one must match

    @field_validator("text_any")
    @classmethod
    def _compilable(cls, patterns):
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"bad pattern {pattern!r}: {exc}") from exc
        return patterns

    @model_validator(mode="after")
    def _not_empty(self) -> "Matcher":
        if not (self.kind or self.speaker or self.attributes or self.text_any or self.pii or self.any_of):
            raise ValueError("a matcher needs at least one condition")
        return self

    def kinds(self):
        if self.kind:
            yield self.kind
        for option in self.any_of:
            yield from option.kinds()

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
        if self.text_any:
            view = match_view(event.text or "")
            if not any(re.search(pattern, view) for pattern in self.text_any):
                return False
        if self.pii and not find_pii(event.text or "") & set(self.pii):
            return False
        return not self.any_of or any(option.matches(event) for option in self.any_of)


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
    # "review" is for heuristic rules: a person decides, the call does not pass.
    effect: Literal["violation", "review"] = "violation"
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


class ForbidRule(RuleBase):
    """No event may match."""

    type: Literal["forbid"]
    match: Matcher


class NumericLimitRule(RuleBase):
    """A numeric attribute of matching events must stay within bounds."""

    type: Literal["numeric_limit"]
    match: Matcher
    attribute: str
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _bounded(self) -> "NumericLimitRule":
        if self.min is None and self.max is None:
            raise ValueError("give min, max or both")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min is larger than max")
        return self


class AllowedValuesRule(RuleBase):
    """A text attribute of matching events must be one of the permitted values."""

    type: Literal["allowed_values"]
    match: Matcher
    attribute: str
    allowed: frozenset[str] = Field(min_length=1)


Rule = Annotated[
    TimeWindowRule | MustPrecedeRule | NeverAfterRule | ForbidRule | NumericLimitRule | AllowedValuesRule,
    Field(discriminator="type"),
]


class PolicyFile(Strict):
    name: str
    version: str
    # Event kinds the rules understand. Anything else sends the call to review,
    # so a misspelled kind in the platform log cannot silently pass.
    event_kinds: frozenset[str] = Field(min_length=1)
    # Kinds that must carry a readable transcript, or text rules cannot judge them.
    transcribed_kinds: frozenset[str] = frozenset()
    rules: tuple[Rule, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _coherent(self) -> "PolicyFile":
        if not self.transcribed_kinds <= self.event_kinds:
            raise ValueError("transcribed_kinds must all be listed in event_kinds")
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("rule ids must be unique")
        for rule in self.rules:
            for _, value in rule:
                if isinstance(value, Matcher):
                    unlisted = sorted(set(value.kinds()) - self.event_kinds)
                    if unlisted:
                        raise ValueError(f"rule {rule.id} uses unlisted event kinds {unlisted}")
        return self


class Policy(Strict):
    spec: PolicyFile
    version: str  # declared version plus a hash of the file, so any edit shows


def load_policy(path: str | Path) -> Policy:
    raw = Path(path).read_bytes()
    spec = PolicyFile.model_validate(yaml.safe_load(raw))
    return Policy(spec=spec, version=f"{spec.version}+{hashlib.sha256(raw).hexdigest()[:12]}")
