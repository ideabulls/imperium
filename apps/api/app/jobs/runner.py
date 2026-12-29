"""Job runner, driven by the scheduler's tick. Each tick enqueues the fixed
daily jobs that have come due, then runs queued jobs for up to ~60 seconds,
and last sends any email and phone alert that is due."""

import time
from datetime import datetime, timedelta

import structlog

from app.core import clock, db
from app.jobs.handlers import HANDLERS
from app.modules.email import outbox
from app.modules.notifications import push

log = structlog.get_logger()

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


async def enqueue_due(now: datetime) -> int:
    """Create one job per schedule per day once its time has passed (WAT).
    The idempotency key makes a second tick a no-op."""
    today = now.date()
    dow = DAYS[today.weekday()]
    n = 0
    async with db.transaction() as conn:
        rows = await conn.fetch(
            "select * from ops.schedules where active and $1 = any(days) for update", dow
        )
        for s in rows:
            if s["at_time"] is not None:
                due_at = datetime.combine(today, s["at_time"], tzinfo=clock.WAT)
                if now < due_at or (s["last_run_at"] and s["last_run_at"] >= due_at):
                    continue
                key = f"{s['key']}:{today.isoformat()}"
            else:
                every = timedelta(minutes=s["every_minutes"] or 60)
                if s["last_run_at"] and now - s["last_run_at"] < every:
                    continue
                key = f"{s['key']}:{now.strftime('%Y-%m-%dT%H:%M')}"
            created = await conn.fetchval(
                """insert into ops.jobs (kind, payload, idempotency_key)
                   values ($1, $2, $3) on conflict (idempotency_key) do nothing returning id""",
                s["job_kind"],
                {"day": today.isoformat(), "schedule": s["key"]},
                key,
            )
            await conn.execute(
                "update ops.schedules set last_run_at = $2 where key = $1", s["key"], now
            )
            n += 1 if created else 0
    return n


async def run_jobs(budget_seconds: float = 60) -> int:
    started = time.monotonic()
    ran = 0
    while time.monotonic() - started < budget_seconds:
        async with db.connection() as conn:
            job = await conn.fetchrow("select * from ops.claim_job(600)")
        if job is None or job["id"] is None:
            break
        handler = HANDLERS.get(job["kind"])
        try:
            note = await handler(job["payload"]) if handler else "no handler yet"
            async with db.connection() as conn:
                await conn.execute(
                    """update ops.jobs set status = 'done', finished_at = now(),
                         locked_until = null, last_error = null, state = $2 where id = $1""",
                    job["id"],
                    {"result": note},
                )
            log.info("job.done", kind=job["kind"], result=note)
        except Exception as e:  # noqa: BLE001 - a failed job must not stop the tick
            failed = job["attempts"] >= job["max_attempts"]
            async with db.connection() as conn:
                await conn.execute(
                    """update ops.jobs set status = $2::ops.job_status, locked_until = null,
                         last_error = $3,
                         run_after = now() + make_interval(mins => 2 * attempts)
                       where id = $1""",
                    job["id"],
                    "failed" if failed else "queued",
                    f"{type(e).__name__}: {e}"[:500],
                )
            log.error("job.failed", kind=job["kind"], error=str(e))
        ran += 1
    return ran


async def tick() -> tuple[int, int]:
    queued = await enqueue_due(clock.now_wat())
    ran = await run_jobs()
    try:
        prepared, attempted = await outbox.run()
        if prepared or attempted:
            log.info("email.run", prepared=prepared, attempted=attempted)
    except Exception as e:  # noqa: BLE001 - a problem with email must not stop the scheduler
        log.error("email.run_failed", error=f"{type(e).__name__}: {e}"[:300])
    try:
        if alerts := await push.run():
            log.info("push.run", alerts=alerts)
    except Exception as e:  # noqa: BLE001 - nor may a problem with phone alerts
        log.error("push.run_failed", error=f"{type(e).__name__}: {e}"[:300])
    return queued, ran
