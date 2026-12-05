"""HTTP interface: accept calls, report verdicts. No auditing happens here."""

import io
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
import redis
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from psycopg_pool import PoolTimeout

from voiceaudit.domain.records import read_records
from voiceaudit.engine.policy import load_policy
from voiceaudit.pipeline.config import Settings
from voiceaudit.pipeline.queue import Queue
from voiceaudit.pipeline.store import Store
from voiceaudit.report import build_report

MAX_BODY_BYTES = 20_000_000
log = logging.getLogger("voiceaudit.api")

STATIC = Path(__file__).parent / "static"
# URL -> (file, content type). A fixed list: no path from the request reaches the disk.
DASHBOARD_FILES = {
    "/dashboard": ("dashboard.html", "text/html"),
    "/dashboard.js": ("dashboard.js", "text/javascript"),
    "/dashboard.css": ("dashboard.css", "text/css"),
}
# The page may load only its own files and call only this server; no inline script.
DASHBOARD_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


def serve_file(name: str, media_type: str):
    def endpoint():
        return FileResponse(STATIC / name, media_type=media_type, headers=DASHBOARD_HEADERS)

    return endpoint


def create_app(settings: Settings) -> FastAPI:
    policy = load_policy(settings.policy_path)
    store = Store(settings.database_url)
    queue = Queue(settings)

    @asynccontextmanager
    async def lifespan(app):
        store.init_schema()
        yield
        store.close()

    app = FastAPI(title="voiceaudit", lifespan=lifespan)

    def database_down(request, exc):
        return JSONResponse({"detail": "database unavailable, nothing was accepted"}, status_code=503)

    app.add_exception_handler(psycopg.OperationalError, database_down)
    app.add_exception_handler(PoolTimeout, database_down)

    def accept(body: bytes) -> dict:
        records = list(read_records(io.BytesIO(body)))
        if not records:
            raise HTTPException(400, "no records in request body")
        ids, duplicates = store.ingest(records, policy)  # durable from here on
        try:
            queue.ensure_group()
            queue.publish(ids)
            store.mark_published(ids)
        except redis.RedisError as exc:
            # Still accepted: a worker's sweep will queue these later.
            log.error("could not queue %d records: %s", len(ids), type(exc).__name__)
        return {"received": len(records), "duplicates": duplicates, "queued": len(ids)}

    @app.post("/calls", status_code=202)
    async def post_calls(request: Request):
        """Body: one JSON call per line."""
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                raise HTTPException(413, f"body larger than {MAX_BODY_BYTES} bytes; send in parts")
        return await run_in_threadpool(accept, bytes(body))

    @app.get("/report")
    def report():
        ledger, pending_calls, pending_records = store.load(policy)
        return {**build_report(ledger), "pending_records": pending_records, "pending_calls": pending_calls}

    @app.get("/pending")
    def pending():
        return {"pending_records": store.pending_count(policy.version)}

    @app.get("/calls/{call_id:path}")
    def call(call_id: str):
        if not call_id or "\x00" in call_id:
            raise HTTPException(404, "unknown call")
        ledger, pending_calls, _ = store.load(policy, call_id)
        if pending_calls:
            return {"call_id": call_id, "status": "pending"}
        outcomes = build_report(ledger)["calls"]
        if not outcomes:
            raise HTTPException(404, "unknown call")
        return {"status": "done", **outcomes[0]}

    @app.get("/health")
    def health():
        store.pending_count(policy.version)
        return {"status": "ok", "policy_version": policy.version}

    for url, (name, media_type) in DASHBOARD_FILES.items():
        app.add_api_route(url, serve_file(name, media_type), methods=["GET"], include_in_schema=False)

    return app
