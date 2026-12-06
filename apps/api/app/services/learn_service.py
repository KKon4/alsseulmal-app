"""즉시 학습 (ADR-010 ⑤ Learn): 번역 중 만난 미등록 표현에 말뭉치 사용례가 충분하면, 응답 뒤 백그라운드에서
Claude 초안 → 사전 승격까지 바로 돌린다. 다음 사용자는 같은 표현을 사전 히트로 받는다.

- 작업 종류 'draft_term' (jobs 테이블 + asyncio 태스크). 같은 표현은 24시간에 한 번만.
- 초안·승격 로직은 채굴 파이프라인(mining_service)을 그대로 쓴다 — 시드·사람 검증 보호 규칙 포함.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import get_llm
from app.models import Group, Job, TermCandidate
from app.services import jobs, lexicon_service
from app.settings import get_settings

log = logging.getLogger("alss.learn")
_tasks: set[asyncio.Task[None]] = set()

RECENT_SQL = sql(
    "SELECT 1 FROM jobs WHERE kind = 'draft_term' AND payload->>'surface' = :s "
    "AND created_at > now() - interval '24 hours' LIMIT 1"
)


async def schedule(db: AsyncSession, surfaces: list[str], user_id: int | None, *, from_knowledge: bool = False) -> int:
    """응답을 보낸 뒤 돌 작업을 건다 (커밋은 호출부). 반환: 새로 건 작업 수.

    from_knowledge: 지식DB(llm_knowledge)의 조사 결과를 초안으로 그대로 승격 (LLM 호출 없음).
    """
    n = 0
    for surface in dict.fromkeys(surfaces):
        if not surface or len(surface) > 40:
            continue
        if (await db.execute(RECENT_SQL, {"s": surface})).first() is not None:
            continue
        job = await jobs.enqueue(db, "draft_term", {"surface": surface, "from_knowledge": from_knowledge}, user_id)
        await db.flush()
        _spawn(job.id)
        n += 1
    return n


def _spawn(job_id: int) -> None:
    """요청 처리와 분리된 태스크로 (FastAPI BackgroundTasks와 같은 효과, 서비스 계층에서도 쓸 수 있게)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_run_later(job_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


_gate: asyncio.Semaphore | None = None


async def _run_later(job_id: int) -> None:
    global _gate
    await asyncio.sleep(get_settings().LEARN_DELAY_S)  # 응답 커밋이 끝난 뒤
    if _gate is None:
        _gate = asyncio.Semaphore(get_settings().LEARN_CONCURRENCY)
    async with _gate:  # 초안 호출 동안 DB 연결을 잡고 있으므로 동시 작업 수를 묶는다 (풀 고갈 방지)
        await jobs.run(job_id)


@jobs.register("draft_term", retries=1, backoff_s=5.0)
async def _draft_term_job(db: AsyncSession, job: Job) -> dict[str, Any]:
    from app.services import mining_service as ms

    surface = str(job.payload.get("surface") or "")
    row = (
        await db.execute(select(TermCandidate).where(TermCandidate.surface == surface).limit(1))
    ).scalar_one_or_none()
    if job.payload.get("from_knowledge"):
        return await _from_knowledge(db, surface, row)
    if row is None:
        return {"skipped": "no candidate"}
    if row.status == "promoted" or str(row.reason).startswith(("slur", "derogatory", "blocklist")):
        return {"skipped": row.status}
    groups = [c for (c,) in (await db.execute(select(Group.code))).all()]
    status = row.status
    llm = get_llm()
    if status != "drafted":
        status = await ms.draft_candidate(db, llm, row, groups, timeout=get_settings().LLM_TIMEOUT_S * 2)
    if status != "drafted":
        return {"status": status, "reason": row.reason}
    if llm.provider == "claude_cli" and isinstance(row.draft, dict) and not row.draft.get("model"):
        row.draft = {**row.draft, "model": "claude-cli"}  # Claude 판정은 규칙 게이트보다 우선 (claude_vouched)
        await db.flush()
    res = await ms.promote_candidate(db, row)
    await db.commit()
    lexicon_service.invalidate()
    log.info(
        json.dumps(
            {"event": "learn", "surface": surface, "action": res.action, "status": res.status, "group": res.group},
            ensure_ascii=False,
        )
    )
    return {"status": "drafted", "action": res.action, "term_id": res.term_id, "group": res.group}


async def _from_knowledge(db: AsyncSession, surface: str, row: TermCandidate | None) -> dict[str, Any]:
    """지식DB 조사 결과 → 후보 초안 → 승격. 조사 confidence·known은 호출부가 이미 걸렀다."""
    from app.models import LlmKnowledge
    from app.services import knowledge_service as ks
    from app.services import mining_service as ms

    k_row = (
        await db.execute(select(LlmKnowledge).where(LlmKnowledge.key == ks.key_of(surface)).limit(1))
    ).scalar_one_or_none()
    if k_row is None or not k_row.known:
        return {"skipped": "no knowledge"}
    if row is None:
        row = TermCandidate(
            surface=surface,
            freq=0,
            freq_by_source={"research": 1},
            evidence=[{"text": str(e)} for e in (k_row.examples or [])[:3]],
            status="new",
        )
        db.add(row)
        await db.flush()
    if row.status == "promoted":
        return {"skipped": "promoted"}
    k = ks._from_row(k_row)
    row.draft, row.status, row.reason = k.as_draft(), "drafted", ""
    if not row.evidence and k.examples:
        row.evidence = [{"text": e} for e in k.examples[:3]]
    await db.flush()
    res = await ms.promote_candidate(db, row)
    if res.term_id:
        k_row.term_id = res.term_id
    await db.commit()
    lexicon_service.invalidate()
    log.info(
        json.dumps(
            {"event": "learn", "surface": surface, "from": "knowledge", "action": res.action}, ensure_ascii=False
        )
    )
    return {"status": "drafted", "from": "knowledge", "action": res.action, "term_id": res.term_id, "note": res.note}
