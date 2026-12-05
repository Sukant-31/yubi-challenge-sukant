"""The submit client gives up on a stall, not on a large batch."""

import io
import json

import pytest

from voiceaudit.pipeline import client


def fake_service(monkeypatch, pending_counts):
    counts = iter(pending_counts)
    clock = [0.0]

    def request(url, data=None):
        if data is not None:
            return {"received": data.count(b"\n")}
        if url.endswith("/pending"):
            return {"pending_records": next(counts)}
        return {"report": True}

    monkeypatch.setattr(client, "_request", request)
    monkeypatch.setattr(client.time, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(client.time, "sleep", lambda _: clock.__setitem__(0, clock[0] + 50))
    return io.BytesIO(json.dumps({}).encode() + b"\n")


def test_slow_but_steady_progress_never_times_out(monkeypatch):
    stream = fake_service(monkeypatch, [500, 400, 300, 200, 100, 0])  # 250 s in all
    report, timings = client.submit(stream, "http://x", stall_s=120)
    assert report == {"report": True} and timings["total_s"] > 120


def test_no_progress_times_out(monkeypatch):
    stream = fake_service(monkeypatch, [500, 400, 400, 400, 400, 400])
    with pytest.raises(TimeoutError, match="400 records still pending"):
        client.submit(stream, "http://x", stall_s=120)
