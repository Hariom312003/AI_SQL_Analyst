#!/bin/sh
# Runs the load test at several concurrency levels and writes loadtests/results/.
set -e
host=${1:-http://localhost:8000}
mkdir -p loadtests/results
for users in 10 50 100 250; do
  locust -f loadtests/locustfile.py --host "$host" --headless -u $users -r 25 -t 60s \
    --only-summary --csv loadtests/results/u$users 2>/dev/null || true
done
