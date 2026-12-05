# Load measurements (M4)

Raw output is in `bench/results/`. Reproduce with `./bench/run.sh`.
Scores for the language rules on an AI-assisted test set are in [ACCURACY.md](ACCURACY.md).

## Conditions

- Commit `c50fea6`, 5 Dec 2026. i7-13700H laptop (20 threads), 15 GiB RAM,
  Linux 7.2.11, Docker 29.9.2, Compose 5.6.1.
- **Running on battery** (CPU governor `performance`). Other software was running,
  including two containers from an unrelated project (one restarting in a loop).
  Treat figures as indicative of this machine, not as a controlled lab result.
- Load generator, API, workers, PostgreSQL and Redis all share the one machine.
- Data is synthetic (seed 100), padded so each transcript line is unique. The
  padding left verdict counts unchanged on a 1,000-record check per workload.
  A typical record is about 1.4 kB with about 10 events.

## Engine only (one process, no services; median of 3 runs)

| Workload | Records/s (min-max) | p50 ms | p99 ms |
|---|---|---|---|
| Generator text as is (cache-friendly, flattering) | 5019 (5009-5019) | 0.19 | 0.34 |
| Unique text | 3365 (3299-3398) | 0.29 | 0.54 |
| Unique text, +50 lines per call (11 kB) | 311 (305-312) | 3.3 | 4.5 |
| Unique text, +200 lines per call (40 kB) | 72 (72-72) | 14.1 | 19.9 |

Latency percentiles are from the last of the three runs.

## Pipeline: 21,237 records (20,000 calls) sent at once, 3 runs each

| Workers | Records/s median (min-max) |
|---|---|
| 1 | 289 (286-292) |
| 2 (default) | 385 (356-389) |
| 4 | 740 (734-756) |
| 8 | 1361 (1340-1363) |

All 12 runs: every record accounted for, none pending, none audited twice.
The API accepted each batch in 3.0-4.2 s. More than 8 workers was not tried.
Why 2 workers gain less over 1 than 4 do over 2 was not investigated.

## One day of volume: 105,889 records (100,000 calls), 2 workers, 1 run

| Measure | Result |
|---|---|
| Accepted by the API | 18.2 s |
| All verdicts stored | 289 s (366 records/s) |
| Accounted for | 102,958 rows + 2,931 duplicates; 0 pending; 0 retried |
| Time from accept to verdict (sent all at once, so mostly queueing) | p50 133 s, p99 268 s |
| `GET /report` | 4.3 s, 37 MB; equal to the offline audit |
| API memory after the report | 330 MiB |
| Worker memory | about 40 MiB each |
| `records` table size right after the run | 368 MB |

## Steady arrival rate, 2 workers, 1 run each

Latency is from the moment a call was due to be sent until its verdict was stored.

| Calls/s | Duration | Calls | Achieved/s | p50 | p95 | p99 | max |
|---|---|---|---|---|---|---|---|
| 3 | 120 s | 360 | 3.0 | 11 ms | 14 ms | 17 ms | 515 ms |
| 30 | 90 s | 2,700 | 30.0 | 10 ms | 13 ms | 17 ms | 512 ms |
| 30, +50 lines | 90 s | 2,700 | 30.0 | 14 ms | 17 ms | 21 ms | 520 ms |
| 100 | 60 s | 6,000 | 100.0 | 15 ms | 26 ms | 97 ms | 534 ms |
| 200 | 60 s | 12,000 | 200.0 | 27 ms | 52 ms | 273 ms | 568 ms |
| 400 | 60 s | 24,000 | 332.7 | 6.9 s | 11.6 s | 12.1 s | 12.2 s |

400/s is over capacity: the backlog grew, so its latencies depend on duration.
A maximum near 0.5 s appears in every run. A likely cause is the script resetting
the stream just before sending, but this was **not verified**.

100,000 calls a day averages 1.2/s, or 2.8/s if packed into 10 hours.

## Longer calls through the pipeline

5,303 records with 50 extra lines each, 2 workers, 1 run: 238 records/s.

## Where the time goes (experiment, not the shipped setting)

With PostgreSQL `synchronous_commit=off`, 2 workers reached 1447 records/s
(1439-1487, 3 runs), against 385 with the shipped setting. So waiting for commits
to reach disk dominates at this call size. Workers sat at a median of about 16%
of one CPU during the 100,000-call run. The setting stays **on**: turning it off
can lose recently acknowledged writes in a crash, which breaks "no accepted call
is lost".

## At 10x (1,000,000 calls a day)

- Arrival: 11.6/s average, 28/s over 10 hours. 30/s was measured at p99 17 ms.
- Not measured: a 1,000,000-record run, or anything lasting more than minutes.
- Expected limits, from the figures above (projections, not measurements):
  - Storage: about 3.6 kB per row here, so roughly 3.6 GB a day at 10x. Needs
    retention and date partitioning.
  - `GET /report` loads everything: needs SQL aggregates and paging.
  - Commit waits: claim and finish rows in batches, so one flush covers many.
  - Long transcripts are CPU-bound (72 records/s per process at 40 kB): add
    worker processes.
