"""비동기 작업 (2장): jobs 행 + FastAPI BackgroundTasks. 규모가 커지면 Celery/Redis로 (같은 handler 재사용).

handler(db, job) -> dict(result). 예외면 attempts+1 후 재시도(백오프), 다 쓰면 failed.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_sessionmaker
from app.models import Job

log = logging.getLogger("alss.jobs")
Handler = Callable[[AsyncSession, Job], Awaitable[dict[str, Any]]]
HANDLERS: dict[str, tuple[Handler, int, float]] = {}  # kind -> (handler, 재시도 횟수, 백오프 초)


def register(kind: str, retries: int = 0, backoff_s: float = 0.0) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        HANDLERS[kind] = (fn, retries, backoff_s)
        return fn

    return deco


async def enqueue(db: AsyncSession, kind: str, payload: dict[str, Any], user_id: int | None) -> Job:
    job = Job(kind=kind, payload=payload, user_id=user_id, status="queued")
    db.add(job)
    await db.flush()
    return job


async def run(job_id: int) -> None:
    """BackgroundTasks에서 호출. 자기 세션을 연다."""
    async with get_sessionmaker()() as db:
        # 원자적으로 가져가기: queued인 것만 running으로 (같은 작업이 두 번 돌지 않게)
        claimed = (
            await db.execute(
                update(Job).where(Job.id == job_id, Job.status == "queued").values(status="running").returning(Job.id)
            )
        ).scalar_one_or_none()
        await db.commit()
        if claimed is None:
            return
        job = await db.get(Job, job_id)
        if job is None or job.kind not in HANDLERS:
            return
        handler, retries, backoff = HANDLERS[job.kind]
        while True:
            job.status, job.attempts = "running", job.attempts + 1
            await db.commit()
            try:
                result = await handler(db, job)
                job.status, job.result, job.error = "done", result, None
                job.finished_at = datetime.now(UTC)
                await db.commit()
                log.info(
                    json.dumps({"event": "job", "id": job.id, "kind": job.kind, "ok": True, "attempts": job.attempts})
                )
                return
            except Exception as e:  # noqa: BLE001 — 작업 실패는 기록하고 재시도
                await db.rollback()
                job = await db.get(Job, job_id)
                assert job is not None
                log.warning(
                    json.dumps({"event": "job", "id": job.id, "kind": job.kind, "ok": False, "err": type(e).__name__})
                )
                if job.attempts > retries:
                    job.status, job.error = "failed", str(e)[:500]
                    job.finished_at = datetime.now(UTC)
                    await db.commit()
                    from app.services import job_hooks

                    await job_hooks.on_failed(db, job)
                    await db.commit()
                    return
                job.error = str(e)[:500]
                await db.commit()
                await asyncio.sleep(backoff)


async def housekeeping(db: AsyncSession) -> dict[str, int]:
    """1분마다: (1) 재시작 등으로 남은 queued 작업 다시 돌리기 (2) 건네지 못한 전사문 30분 뒤 지우기."""
    from datetime import timedelta

    from sqlalchemy import select

    now = datetime.now(UTC)
    # 재시작 등으로 running에 멈춘 작업(15분 넘게 끝나지 않음) → queued로 되돌려 다시 돌린다
    await db.execute(
        update(Job)
        .where(Job.status == "running", Job.finished_at.is_(None), Job.created_at < now - timedelta(minutes=15))
        .values(status="queued", created_at=now - timedelta(minutes=3))
    )
    await db.commit()
    stale = list(
        (
            await db.execute(
                select(Job.id).where(Job.status == "queued", Job.created_at < now - timedelta(minutes=2)).limit(20)
            )
        ).scalars()
    )
    old = list(
        (
            await db.execute(
                select(Job).where(
                    Job.kind == "transcribe",
                    Job.status == "done",
                    Job.finished_at < now - timedelta(minutes=30),
                    Job.result["text"].isnot(None),
                )
            )
        ).scalars()
    )
    for j in old:
        j.result = {"expired": True}
    await db.commit()
    for jid in stale:
        await run(jid)
    return {"requeued": len(stale), "expired": len(old)}
