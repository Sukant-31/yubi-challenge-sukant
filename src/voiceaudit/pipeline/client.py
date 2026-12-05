"""Send a JSONL stream to the API, wait for the audits, return the report."""

import json
import time
import urllib.request

CHUNK_BYTES = 2_000_000
REQUEST_TIMEOUT_S = 600  # /report grows with the number of stored calls


def _request(url: str, data: bytes | None = None) -> dict:
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/x-ndjson"})
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
        return json.load(response)


def _chunks(stream):
    chunk, size = [], 0
    for line in stream:
        if not line.strip():
            continue
        if not line.endswith(b"\n"):
            line += b"\n"
        chunk.append(line)
        size += len(line)
        if size >= CHUNK_BYTES:
            yield b"".join(chunk)
            chunk, size = [], 0
    if chunk:
        yield b"".join(chunk)


def submit(stream, url: str, stall_s: float) -> tuple[dict, dict]:
    """Returns (report, timings).

    Raises TimeoutError only when nothing has finished for `stall_s` seconds, so
    the size of the batch does not matter.
    """
    started = time.perf_counter()
    received = 0
    for chunk in _chunks(stream):
        received += _request(f"{url}/calls", chunk)["received"]
    accepted_at = time.perf_counter()
    if not received:
        raise ValueError("no records in input")
    fewest, progressed_at = None, accepted_at
    while (waiting := _request(f"{url}/pending")["pending_records"]) > 0:
        if fewest is None or waiting < fewest:
            fewest, progressed_at = waiting, time.perf_counter()
        elif time.perf_counter() - progressed_at > stall_s:
            raise TimeoutError(f"{waiting} records still pending and none finished for {stall_s:.0f}s")
        time.sleep(0.2)
    finished = time.perf_counter()
    timings = {"records": received, "ingest_s": accepted_at - started, "total_s": finished - started}
    return _request(f"{url}/report"), timings
