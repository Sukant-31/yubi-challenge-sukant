"""Command line: `audit` a JSONL file, or `generate` synthetic calls."""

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

    args = parser.parse_args(argv)
    return args.handler(args)
