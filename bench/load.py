"""Load measurements. Prints one JSON object.

  engine  audit speed of the pure engine, one process, no services
  burst   send everything at once through API -> queue -> workers -> database
  rate    send at a fixed arrival rate and measure time to a stored verdict

`burst` and `rate` empty the records table and the stream first: run them only
against a disposable stack (bench/run.sh does).
"""

import argparse
import hashlib
import io
import json
import random
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from voiceaudit.detectors import normalize, pii
from voiceaudit.domain.records import parse_record, read_records
from voiceaudit.engine.evaluator import audit_record
from voiceaudit.engine.ledger import Ledger
from voiceaudit.engine.policy import load_policy
from voiceaudit.report import build_report
from voiceaudit.synth.generator import generate

POLICY = "policies/default.yaml"
SPOKEN_KINDS = ("utterance", "account_disclosure", "payment_request")
# Neutral words for padding transcripts; checked below not to change any verdict.
VOCABULARY = (
    "the", "file", "your", "please", "note", "today", "meeting", "branch", "form",
    "copy", "update", "address", "time", "detail", "thank", "morning", "office",
)


def _tag(*parts) -> str:
    """Eight letters, fixed by the inputs, so redeliveries stay identical."""
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return "".join(chr(ord("a") + byte % 26) for byte in digest[:8])


def workload(count: int, seed: int, extra_events: int = 0, unique_text: bool = True) -> list[str]:
    """Generator output made less repetitive, and optionally longer.

    The generator reuses a few sentences, so the detectors' caches would answer
    almost everything and flatter the speed. `unique_text` gives every line of
    every call its own wording.
    """
    lines, _ = generate(count=count, seed=seed)
    out = []
    for line in lines:
        try:
            call = json.loads(line)
        except ValueError:
            out.append(line)  # deliberately truncated record
            continue
        events = call["events"]
        if extra_events:
            rng = random.Random(call["call_id"])
            filler = [
                {
                    "kind": "utterance",
                    "speaker": "agent" if i % 2 else "customer",
                    "text": " ".join(rng.choice(VOCABULARY) for _ in range(14)),
                    "at": events[1]["at"],
                }
                for i in range(extra_events)
            ]
            events = events[:2] + filler + events[2:]
        for seq, event in enumerate(events):
            event["seq"] = seq
            if unique_text and event["kind"] in SPOKEN_KINDS and event.get("text"):
                event["text"] = f"{event['text']} {_tag(call['call_id'], seq)}"
        call["events"] = events
        out.append(json.dumps(call))
    return out


def percentiles(values: list[float]) -> dict:
    ordered = sorted(values)

    def at(q):
        return ordered[min(len(ordered) - 1, int(q * len(ordered)))]

    return {"n": len(ordered), "p50": at(0.50), "p95": at(0.95), "p99": at(0.99), "max": ordered[-1]}


def _clear_caches() -> None:
    for function in (normalize.match_view, normalize.digit_view, pii.find_pii):
        function.cache_clear()


def _verdicts(policy, lines) -> dict:
    ledger = Ledger(policy)
    for line in lines:
        ledger.add(parse_record(line.encode()))
    return build_report(ledger)["summary"]["verdicts"]


def run_engine(args) -> dict:
    policy = load_policy(POLICY)
    results = []
    for name, count, extra, unique in (
        ("repeated text (cache-friendly)", args.calls, 0, False),
        ("unique text", args.calls, 0, True),
        ("unique text, +50 lines per call", args.calls // 5, 50, True),
        ("unique text, +200 lines per call", args.calls // 20, 200, True),
    ):
        lines = workload(count, args.seed, extra, unique)
        sample = lines[:1000]
        base = workload(count, args.seed, 0, False)[:1000]
        neutral = _verdicts(policy, sample) == _verdicts(policy, base)
        raw = [line.encode() for line in lines]
        rates, latencies = [], []
        for _ in range(args.repeats):
            _clear_caches()
            times = []
            started = time.perf_counter()
            for item in raw:
                t = time.perf_counter()
                audit_record(parse_record(item), policy)
                times.append((time.perf_counter() - t) * 1000)
            rates.append(len(raw) / (time.perf_counter() - started))
            latencies = times  # last repeat
        results.append(
            {
                "workload": name,
                "records": len(raw),
                "mean_bytes": round(statistics.mean(map(len, raw))),
                "records_per_s": {"median": statistics.median(rates), "min": min(rates), "max": max(rates)},
                "latency_ms": percentiles(latencies),
                "padding_left_verdicts_unchanged": neutral,
            }
        )
    return {"mode": "engine", "seed": args.seed, "repeats": args.repeats, "results": results}


def _get(url, data=None, timeout=900):
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/x-ndjson"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _pending(url) -> int:
    return json.loads(_get(f"{url}/pending"))["pending_records"]


def _reset():
    from voiceaudit.pipeline.config import from_env
    from voiceaudit.pipeline.queue import Queue
    from voiceaudit.pipeline.store import Store

    settings = from_env()
    store = Store(settings.database_url, 2)
    queue = Queue(settings)
    with store.pool.connection() as conn:
        conn.execute("TRUNCATE records")
    queue.client.delete(settings.stream)
    queue.ensure_group()
    return store


def _wait(url, limit_s) -> None:
    deadline = time.monotonic() + limit_s
    while _pending(url):
        if time.monotonic() > deadline:
            raise TimeoutError(f"{_pending(url)} still pending after {limit_s}s")
        time.sleep(0.5)


def run_burst(args) -> dict:
    from voiceaudit.pipeline.client import _chunks

    lines = workload(args.calls, args.seed, args.extra_events)
    payload = "".join(line + "\n" for line in lines).encode()
    store = _reset()
    started = time.time()
    for chunk in _chunks(io.BytesIO(payload)):
        _get(f"{args.url}/calls", chunk)
    accepted = time.time()
    _wait(args.url, args.limit)
    with store.pool.connection() as conn:
        rows, duplicates, pending, queued, retried, finished = conn.execute(
            "SELECT count(*), coalesce(sum(duplicates), 0), count(*) FILTER (WHERE result IS NULL), "
            "count(*) FILTER (WHERE attempts > 0), count(*) FILTER (WHERE attempts > 1), "
            "extract(epoch FROM max(finished_at))::float8 FROM records"
        ).fetchone()
        latency = conn.execute(
            "SELECT percentile_cont(ARRAY[0.5, 0.95, 0.99, 1.0]) WITHIN GROUP "
            "(ORDER BY extract(epoch FROM finished_at - created_at)) FROM records WHERE attempts > 0"
        ).fetchone()[0]
        db_bytes = conn.execute("SELECT pg_total_relation_size('records')").fetchone()[0]
    result = {
        "mode": "burst",
        "label": args.label,
        "calls": args.calls,
        "records_sent": len(lines),
        "payload_mb": round(len(payload) / 1e6, 1),
        "rows": rows,
        "duplicates": int(duplicates),
        "pending": pending,
        "queued": queued,
        "rows_attempted_more_than_once": retried,
        "accounted_for": rows + int(duplicates) == len(lines) and pending == 0,
        "accept_s": accepted - started,
        "all_stored_s": finished - started,
        "records_per_s": len(lines) / (finished - started),
        "accept_to_verdict_s": dict(zip(("p50", "p95", "p99", "max"), latency)),
        "table_mb": round(db_bytes / 1e6, 1),
    }
    if args.report:
        t = time.perf_counter()
        body = _get(f"{args.url}/report")
        result["report_s"] = time.perf_counter() - t
        result["report_mb"] = round(len(body) / 1e6, 1)
        served = json.loads(body)
        served.pop("pending_records"), served.pop("pending_calls")
        ledger = Ledger(load_policy(POLICY))
        for record in read_records(io.BytesIO(payload)):
            ledger.add(record)
        result["report_equals_offline_audit"] = served == build_report(ledger)
        result["verdicts"] = served["summary"]["verdicts"]
    store.close()
    return result


def run_rate(args) -> dict:
    total = int(args.rate * args.seconds)
    # Distinct valid calls only, so each one has exactly one latency.
    candidates = {}
    for line in workload(int(total * 1.2) + 50, args.seed, args.extra_events):
        record = parse_record(line.encode())
        if record.call:
            candidates.setdefault(record.call_id, line)
    calls = list(candidates.items())[:total]
    per_request = max(1, round(args.rate / 20))  # at most ~20 requests a second
    batches = [calls[i : i + per_request] for i in range(0, len(calls), per_request)]
    store = _reset()
    scheduled = {}

    def send(batch):
        _get(f"{args.url}/calls", "".join(line + "\n" for _, line in batch).encode(), timeout=120)

    start = time.time() + 0.5
    with ThreadPoolExecutor(32) as pool:
        futures, sent = [], 0
        for batch in batches:
            due = start + sent / args.rate
            time.sleep(max(0.0, due - time.time()))
            # Latency counts from when a call was *due*, so a slow API cannot hide.
            scheduled.update({call_id: due for call_id, _ in batch})
            futures.append(pool.submit(send, batch))
            sent += len(batch)
        generator_late_s = time.time() - due
        for future in futures:
            future.result()
    _wait(args.url, args.limit)
    with store.pool.connection() as conn:
        done = conn.execute("SELECT call_key, extract(epoch FROM finished_at)::float8 FROM records").fetchall()
    store.close()
    latency = percentiles([finished - scheduled[key] for key, finished in done])
    return {
        "mode": "rate",
        "label": args.label,
        "target_per_s": args.rate,
        "seconds": args.seconds,
        "calls": len(calls),
        "verdicts_stored": len(done),
        "achieved_per_s": len(calls) / (max(f for _, f in done) - start),
        "load_generator_late_s": generator_late_s,
        "due_to_verdict_s": latency,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("engine", "burst", "rate"))
    parser.add_argument("--url", default="http://api:8000")
    parser.add_argument("--calls", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--extra-events", type=int, default=0)
    parser.add_argument("--rate", type=float, default=3)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--limit", type=float, default=1800)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    print(json.dumps({"engine": run_engine, "burst": run_burst, "rate": run_rate}[args.mode](args)))


if __name__ == "__main__":
    main()
