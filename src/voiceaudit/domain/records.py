"""Turn raw input bytes into records. Never raises on bad input."""

import hashlib
import json
import math
from dataclasses import dataclass

from pydantic import ValidationError

from voiceaudit.detectors.redact import redact
from voiceaudit.domain.models import MAX_ID_LENGTH, Call, is_storable_id

MAX_RECORD_BYTES = 1_000_000


@dataclass(frozen=True)
class Record:
    call_id: str | None  # None when no trustworthy id can be read
    content_hash: str
    call: Call | None  # None when the record is invalid
    errors: tuple[str, ...] = ()
    raw: bytes = b""  # the input bytes, kept only for valid records


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_record(raw: bytes) -> Record:
    raw = raw.strip()
    duplicate_keys: set[str] = set()
    constants: set[str] = set()

    def pairs_hook(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                duplicate_keys.add(key)
            result[key] = value
        return result

    def constant_hook(name):
        constants.add(name)
        return None

    def float_hook(literal):
        value = float(literal)
        if math.isfinite(value):
            return value
        return constant_hook(literal)  # e.g. 1e999 silently becomes infinity

    try:
        data = json.loads(
            raw.decode("utf-8"), object_pairs_hook=pairs_hook, parse_constant=constant_hook, parse_float=float_hook
        )
        # Canonical form: key order and whitespace do not make content "different".
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("ascii")
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return Record(None, sha256_hex(raw), None, (f"unreadable record: {type(exc).__name__}",))

    call_id = _trusted_call_id(data, duplicate_keys)

    problems = []
    if duplicate_keys:
        problems.append("duplicate JSON keys")
    if constants:
        problems.append("non-finite numbers (NaN, Infinity or overflow)")
    if problems:
        # The canonical form lost information, so hash the original bytes.
        return Record(call_id, sha256_hex(raw), None, tuple(problems))

    content_hash = sha256_hex(canonical)
    try:
        call = Call.model_validate(data)
    except (ValidationError, ValueError, OverflowError, RecursionError) as exc:
        return Record(call_id, content_hash, None, _describe(exc))
    return Record(call.call_id, content_hash, call, raw=raw)


def _trusted_call_id(data, duplicate_keys: set[str]) -> str | None:
    if "call_id" in duplicate_keys or not isinstance(data, dict):
        return None
    value = data.get("call_id")
    if isinstance(value, str) and 0 < len(value) <= MAX_ID_LENGTH and is_storable_id(value):
        return value
    return None


def _describe(exc: Exception) -> tuple[str, ...]:
    """Error text without the offending input values, which may hold personal data."""
    if not isinstance(exc, ValidationError):
        return (f"invalid record: {type(exc).__name__}",)
    errors = exc.errors(include_input=False, include_url=False, include_context=False)
    return tuple(f"invalid record: {_location(e['loc'])}: {e['msg']}" for e in errors[:10])


def _location(parts) -> str:
    # Field names can come from the input (unknown fields, attribute keys).
    return ".".join(str(p) if isinstance(p, int) else redact(p, limit=40) for p in parts) or "call"


def read_records(stream, max_bytes: int = MAX_RECORD_BYTES):
    """Yield one Record per non-blank line of a binary JSONL stream."""
    while True:
        line = stream.readline(max_bytes + 1)
        if not line:
            return
        if len(line) > max_bytes and not line.endswith(b"\n"):
            digest = hashlib.sha256(line)
            while True:  # drain the rest of the line without holding it in memory
                rest = stream.readline(max_bytes)
                digest.update(rest)
                if not rest or rest.endswith(b"\n"):
                    break
            yield Record(None, digest.hexdigest(), None, (f"record larger than {max_bytes} bytes",))
            continue
        if line.strip():
            yield parse_record(line)
