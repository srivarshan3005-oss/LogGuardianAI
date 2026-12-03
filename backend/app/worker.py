"""Durable production worker for persisted workflow runs.

Run as a separate supervised process: ``python -m app.worker``.
PostgreSQL row-level SKIP LOCKED claims allow multiple worker processes to
consume the same queue without double-claiming a run. SQLite is supported
only as a single-worker local-development fallback.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import time
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, engine
from app.models import WorkflowRun
from app.services.workflow_engine import execute_run

logger = logging.getLogger("logguardian.worker")


def claim_next_run(db: Session) -> str | None:
    query = db.query(WorkflowRun).filter(WorkflowRun.status == "pending").order_by(WorkflowRun.created_at.asc())
    if engine.dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    run = query.first()
    if run is None:
        return None
    # The committed status transition is the durable claim. Another worker
    # will no longer see this row as pending after the transaction commits.
    run.status = "running"
    run.started_at = datetime.utcnow()
    db.add(run)
    db.commit()
    return run.id


def mark_stale_runs(stale_after_seconds: int = 21600) -> int:
    """Fail stale running runs instead of replaying possibly non-idempotent
    external side effects after a worker crash. Users can explicitly rerun."""
    cutoff = datetime.utcnow() - timedelta(seconds=stale_after_seconds)
    db = SessionLocal()
    try:
        stale = db.query(WorkflowRun).filter(
            WorkflowRun.status == "running", WorkflowRun.started_at.isnot(None),
            WorkflowRun.started_at < cutoff,
        ).all()
        for run in stale:
            run.status = "failed"
            run.error = "Worker lease expired; execution was not replayed to avoid duplicating external side effects. Start a new run after review."
            run.completed_at = datetime.utcnow()
            db.add(run)
        db.commit()
        return len(stale)
    finally:
        db.close()


async def process_one() -> bool:
    db = SessionLocal()
    try:
        run_id = claim_next_run(db)
    finally:
        db.close()
    if not run_id:
        return False
    logger.info("claimed workflow run %s", run_id)
    await execute_run(run_id)
    return True


async def run_worker(poll_seconds: float = 2.0, once: bool = False) -> None:
    if settings.environment.lower() == "production" and engine.dialect.name != "postgresql":
        raise RuntimeError("Production workflow worker requires PostgreSQL row-level locking.")
    recovered = mark_stale_runs()
    if recovered:
        logger.warning("marked %s stale workflow runs failed; no automatic replay performed", recovered)
    stopping = False

    def stop(*_args):
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)

    while not stopping:
        worked = await process_one()
        if once:
            return
        if not worked:
            await asyncio.sleep(max(0.25, poll_seconds))


def main() -> None:
    parser = argparse.ArgumentParser(description="LogGuardianAI durable workflow worker")
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    parser.add_argument("--once", action="store_true", help="process at most one queued workflow run")
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_worker(args.poll_seconds, args.once))


if __name__ == "__main__":
    main()
