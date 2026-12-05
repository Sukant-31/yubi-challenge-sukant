"""Command line: offline `audit`, synthetic `generate`, and the service commands."""

import argparse
import json
import sys
import time

from voiceaudit.domain.records import read_records
from voiceaudit.engine.ledger import Ledger
from voiceaudit.engine.policy import load_policy
from voiceaudit.report import build_report, format_summary
from voiceaudit.synth.generator import generate

DEFAULT_POLICY = "policies/default.yaml"


def run_audit(args) -> int:
    started = time.perf_counter()
    ledger = Ledger(load_policy(args.policy))
    stream = sys.stdin.buffer if args.input == "-" else open(args.input, "rb")
    with stream:
        for record in read_records(stream):
            ledger.add(record)
    if ledger.records_read == 0:
        print("error: no records in input; refusing to report an empty audit as clean", file=sys.stderr)
        return 2
    report = build_report(ledger)
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    print(format_summary(report), file=sys.stderr)
    print(f"Audit time: {time.perf_counter() - started:.3f}s", file=sys.stderr)
    return 0


def run_generate(args) -> int:
    lines, labels = generate(count=args.count, seed=args.seed)
    if args.labels:
        json.dump(labels, sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
    else:
        sys.stdout.writelines(line + "\n" for line in lines)
    return 0


# Service commands import their libraries lazily: the offline audit needs none of them.
def run_serve(args) -> int:
    import uvicorn

    from voiceaudit.api.app import create_app
    from voiceaudit.pipeline.config import from_env

    uvicorn.run(create_app(from_env()), host=args.host, port=args.port, access_log=False)
    return 0


def run_worker(args) -> int:
    from voiceaudit.pipeline.config import from_env
    from voiceaudit.pipeline.worker import main as worker_main

    worker_main(from_env())
    return 0


def run_submit(args) -> int:
    from voiceaudit.pipeline.client import submit

    stream = sys.stdin.buffer if args.input == "-" else open(args.input, "rb")
    try:
        with stream:
            report, timings = submit(stream, args.url, args.stall_timeout)
    except (OSError, ValueError) as exc:  # TimeoutError and HTTP errors are OSErrors
        print(f"error: {exc}", file=sys.stderr)
        return 2
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    print(format_summary(report), file=sys.stderr)
    print(
        f"Sent {timings['records']} records: accepted in {timings['ingest_s']:.2f}s, "
        f"all audited after {timings['total_s']:.2f}s",
        file=sys.stderr,
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="voiceaudit", description=__doc__)
    commands = parser.add_subparsers(required=True)

    audit = commands.add_parser("audit", help="audit a JSONL file of calls")
    audit.add_argument("--input", required=True, help="path, or - for standard input")
    audit.add_argument("--policy", default=DEFAULT_POLICY)
    audit.set_defaults(handler=run_audit)

    gen = commands.add_parser("generate", help="write seeded synthetic calls")
    gen.add_argument("--count", type=int, default=200)
    gen.add_argument("--seed", type=int, default=1)
    gen.add_argument("--labels", action="store_true", help="print expected outcomes instead of calls")
    gen.set_defaults(handler=run_generate)

    serve = commands.add_parser("serve", help="run the HTTP API")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(handler=run_serve)

    commands.add_parser("worker", help="run one audit worker").set_defaults(handler=run_worker)

    send = commands.add_parser("submit", help="send a JSONL file to the API and wait for the report")
    send.add_argument("--input", required=True, help="path, or - for standard input")
    send.add_argument("--url", default="http://127.0.0.1:8000")
    send.add_argument("--stall-timeout", type=float, default=120, help="give up if nothing finishes for this long")
    send.set_defaults(handler=run_submit)

    args = parser.parse_args(argv)
    return args.handler(args)
