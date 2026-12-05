#!/usr/bin/env bash
# Load measurements. Usage: ./bench/run.sh [stage...]   (default: all stages)
# Each result is written to bench/results/<name>.json only if its step succeeds.
# WARNING: recreates the voiceaudit stack, deleting its data volume.
set -euo pipefail
cd "$(dirname "$0")/.."

COMPOSE="docker compose -p voiceaudit"
OUT=bench/results
mkdir -p "$OUT"

log() { echo "[$(date +%T)] $*"; }

fresh() { # fresh <workers>
    log "fresh stack with $1 workers"
    make --no-print-directory down >/dev/null 2>&1
    WORKERS=$1 make --no-print-directory up >/dev/null 2>&1
    $COMPOSE --profile test build -q test >/dev/null 2>&1
}

drive() { # drive <result-name> <load.py arguments...>
    local name=$1
    shift
    log "running $name: $*"
    $COMPOSE --profile test run --rm --no-deps -T test python bench/load.py "$@" 2>"$OUT/$name.err" >"$OUT/$name.tmp"
    mv "$OUT/$name.tmp" "$OUT/$name.json"
    rm -f -- "$OUT/$name.err"
    cat "$OUT/$name.json"
}

environment() {
    {
        echo "date: $(date -Is)"
        echo "commit: $(git rev-parse HEAD)"
        echo "uncommitted source changes: $(git status --porcelain -- src policies docker-compose.yml Dockerfile | wc -l)"
        lscpu | grep -E '^(Model name|CPU\(s\))'
        free -h | sed -n '1,2p'
        echo "kernel: $(uname -r)"
        echo "cpu governor: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo unknown)"
        echo "on mains power: $(cat /sys/class/power_supply/A*/online 2>/dev/null || echo unknown)"
        echo "load average: $(cut -d' ' -f1-3 /proc/loadavg)"
        docker --version
        docker compose version
        # A count only: names of unrelated containers do not belong in the repo.
        echo "other containers running: $(docker ps --format '{{.Names}}' | grep -cv voiceaudit || true)"
    } >"$OUT/environment.txt"
    cat "$OUT/environment.txt"
}

engine() {
    $COMPOSE --profile test build -q test >/dev/null 2>&1
    log "running engine"
    docker run --rm --network none --entrypoint python voiceaudit-test bench/load.py engine --calls 20000 >"$OUT/engine.tmp"
    mv "$OUT/engine.tmp" "$OUT/engine.json"
    cat "$OUT/engine.json"
}

scaling() {
    for workers in 1 2 4 8; do
        fresh "$workers"
        for run in 1 2 3; do
            drive "burst20k_w${workers}_r${run}" burst --calls 20000 --label "workers=$workers"
        done
    done
}

day() { # one full day of volume, default two workers
    fresh 2
    : >"$OUT/day_stats.txt"
    (while sleep 15; do
        date +%T
        docker stats --no-stream --format '{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}' | grep voiceaudit
    done) >>"$OUT/day_stats.txt" 2>/dev/null &
    local sampler=$!
    drive burst100k_w2 burst --calls 100000 --report --label "workers=2"
    kill "$sampler"
    docker stats --no-stream --format '{{.Name}} mem={{.MemUsage}}' | grep voiceaudit >"$OUT/after_report_memory.txt"
    cat "$OUT/after_report_memory.txt"
}

long_calls() {
    fresh 2
    drive burst5k_long_w2 burst --calls 5000 --extra-events 50 --label "workers=2, +50 lines"
}

rates() {
    fresh 2
    drive rate_3 rate --rate 3 --seconds 120 --label "about the 10-hour-day average"
    drive rate_30 rate --rate 30 --seconds 90 --label "about 10x that"
    drive rate_100 rate --rate 100 --seconds 60
    drive rate_200 rate --rate 200 --seconds 60
    drive rate_400 rate --rate 400 --seconds 60
    drive rate_30_long rate --rate 30 --seconds 90 --extra-events 50 --label "10x, +50 lines per call"
}

commit_cost() { # experiment only: how much of the time is waiting for disk flushes?
    fresh 2
    $COMPOSE exec -T postgres psql -U voiceaudit -d voiceaudit -qc "ALTER SYSTEM SET synchronous_commit = off" -c "SELECT pg_reload_conf()" >/dev/null
    for run in 1 2 3; do
        drive "experiment_async_commit_r$run" burst --calls 20000 --label "workers=2, synchronous_commit=off (NOT the shipped setting)"
    done
}

stages=("$@")
[ ${#stages[@]} -gt 0 ] || stages=(environment engine scaling day long_calls rates commit_cost)
for stage in "${stages[@]}"; do
    "$stage"
done
make --no-print-directory down >/dev/null 2>&1
log "finished: ${stages[*]}"
