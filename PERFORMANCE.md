# Performance

Measured on 30 December 2026 on one machine: 2 ARM Cortex-A78 cores, 7.8 GB RAM, PostgreSQL 16 and Redis
local, **one API process**, the load generator on the same machine, and the **offline fake model**. A real
model adds its own latency (seconds) and rate limits, so these show the platform's overhead, not user-facing
answer time. The dataset has 400 rows.

## Load test (60 s per level, 1 to 3 s think time)
`loadtests/run.sh`. All virtual users share one organisation and account.

| Users | Requests | Failures | Req/s | p50 ms | p95 ms | p99 ms | API CPU avg | API peak RSS |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 292 | 0 | 4.9 | 9 | 25 | 200 | 4% | 186 MB |
| 50 | 1,487 | 0 | 24.8 | 9 | 40 | 230 | 21% | 191 MB |
| 100 | 2,889 | 0 | 48.1 | 13 | 77 | 280 | 41% | 194 MB |
| 250 | 4,535 | 0 | 75.6 | 780 | 2,700 | 3,100 | 87% | 222 MB |

CPU is percent of one core. At 250 users latency rises sharply, so one process on this machine is past its
comfortable point. More API processes were not measured. Uncached questions at 250 users: p95 3.2 s.

**Found by this test:** the first run at 250 users had 24 failures of 475 requests and 30 s stalls. Each
streamed answer held a database connection while asking for a second one, which deadlocked the pool. Fixed,
and covered by `tests/saas/test_reliability.py`.

## CSV ingestion (1,000,000 rows, 3 columns)
| | Original app | Platform |
| --- | --- | --- |
| Ready after | 37.7 s | 14.0 s |
| `/health` worst delay meanwhile | 34,700 ms | 12 ms |
| Peak memory | about 690 MB | API 244 MB, worker 73 MB |

Ten organisations uploading 200,000 rows each at once, one worker: all ready in 27.1 s.

## Not measured
Real-model latency, datasets over 1M rows or with many columns, several API processes, network latency,
long soak runs.
