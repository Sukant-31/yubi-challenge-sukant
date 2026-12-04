#!/usr/bin/env bash
# Kill every worker container (SIGKILL) while a batch is being audited, bring
# them back, and require the final report to equal an offline audit of the same
# file. Uses the running project's data volume, so it starts from a fresh stack.
set -euo pipefail
cd "$(dirname "$0")/.."

CALLS=${CALLS:-20000}
SEED=${SEED:-77}
COMPOSE="docker compose -p voiceaudit"
work=out/chaos
mkdir -p "$work"

make --no-print-directory down up build >/dev/null 2>&1
docker run --rm --network none voiceaudit generate --count "$CALLS" --seed "$SEED" >"$work/calls.jsonl"

pending() {
    $COMPOSE exec -T api python -c \
        "import urllib.request,json; print(json.load(urllib.request.urlopen('http://127.0.0.1:8000/pending'))['pending_records'])"
}

$COMPOSE exec -T api python -m voiceaudit submit --timeout 600 --input - \
    <"$work/calls.jsonl" >"$work/stack.json" &
submitter=$!

# Wait until work is under way, then kill.
until left=$(pending) && [ "$left" -gt 500 ]; do sleep 0.2; done
sleep 1
before=$(pending)
$COMPOSE kill -s SIGKILL worker >/dev/null 2>&1
at_kill=$(pending)
echo "killed all workers with $at_kill records still pending (was $before a moment earlier)"
if [ "$at_kill" -eq 0 ]; then
    echo "FAIL: nothing was pending at the kill, so this run proves nothing; raise CALLS" >&2
    exit 1
fi
$COMPOSE up -d worker >/dev/null 2>&1
wait "$submitter"

docker run --rm -i --network none voiceaudit audit --input - <"$work/calls.jsonl" >"$work/offline.json" 2>/dev/null

cat "$work/offline.json" "$work/stack.json" | docker run --rm -i --network none --entrypoint python voiceaudit -c '
import json, sys
text, decoder = sys.stdin.read().strip(), json.JSONDecoder()
offline, end = decoder.raw_decode(text)
stack = json.loads(text[end:])
assert stack.pop("pending_records") == 0 and stack.pop("pending_calls") == []
assert stack == offline, "FAIL: stack report differs from offline audit"
s = stack["summary"]
print("PASS: report equals offline audit:", s["records_read"], "records,", s["calls"], "calls,",
      s["exact_duplicates"], "duplicates,", s["conflicts"], "conflicts")
'
echo "work files: $work"
