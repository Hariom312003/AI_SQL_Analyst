"""Background worker: `python -m backend.saas.worker`. Run as many as needed."""
from __future__ import annotations

import signal
import time

from loguru import logger

from backend.saas.datasets import claim_job, process
from backend.saas.db import init_db


def main() -> None:
    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    init_db()
    logger.info("Ingestion worker started")
    while not stop:
        try:
            job = claim_job()
            if job:
                process(job)
                continue
        except Exception:  # noqa: BLE001 - e.g. the database restarting
            logger.exception("Worker loop error")
        time.sleep(1)


if __name__ == "__main__":
    main()
