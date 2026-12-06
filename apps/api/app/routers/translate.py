import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.ai.embed import Embedder, get_embedder
from app.ai.llm import LLM, get_llm
from app.auth_deps import Principal, current_user, user_or_trial
from app.db import get_db
from app.errors import api_error
from app.models import Translation, User
from app.schemas import Envelope, SaveOut, SourceRef, TranslateIn2, TranslateResult
from app.services import card_service, group_service, jobs, ratelimit, translate_service
from app.settings import get_settings

router = APIRouter(tags=["translate"])


async def _codes(db: AsyncSession, ids: list[int]) -> list[str]:
    by_id = {g.id: g.code for g in await group_service.list_groups(db)}
    bad = [i for i in ids if i not in by_id]
    if bad:
        raise api_error(400, "VALIDATION_ERROR", f"알 수 없는 집단 id: {bad}", "group_ids")
    return list(dict.fromkeys(by_id[i] for i in ids))


@router.post(
    "/translate",
    response_model=Envelope[TranslateResult],
    responses={
        200: {"content": {"text/event-stream": {}}, "description": "stream=true면 SSE: meta → token… → fields → done"}
    },
)
async def translate(
    req: TranslateIn2,
    request: Request,
    db: AsyncSession = Depends(get_db),
    who: Principal = Depends(user_or_trial),
    llm: LLM = Depends(get_llm),
    embedder: Embedder = Depends(get_embedder),
) -> Envelope | EventSourceResponse:
    s = get_settings()
    try:
        ratelimit.check("translate", who.key, s.RATE_TRANSLATE_PER_MIN, 60)
    except ratelimit.RateLimited as e:
        raise api_error(
            429, "RATE_LIMITED", "번역은 1분에 30번까지예요", headers={"Retry-After": str(e.retry_after)}
        ) from e
    if who.user is None:  # 비회원 체험 3회 (S12)
        ip = request.client.host if request.client else "?"
        try:  # 체험 토큰을 바꿔 가며 쓰는 것 보조 한도 (QA2-6)
            ratelimit.check("trial_ip", ip, s.TRIAL_PER_IP_PER_DAY, 86400)
        except ratelimit.RateLimited as e:
            raise api_error(
                403, "TRIAL_EXHAUSTED", "이 네트워크의 체험 번역을 모두 썼어요", "로그인하면 계속 쓸 수 있어요"
            ) from e
        # 같은 토큰의 동시 요청이 함께 통과하지 않게 토큰별 잠금 → 셈 → (서비스가 번역 행을 바로 커밋하며 잠금 해제)
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:t))"), {"t": who.trial_token})
        used = (
            await db.execute(
                select(func.count()).select_from(Translation).where(Translation.trial_token == who.trial_token)
            )
        ).scalar() or 0
        if used >= s.TRIAL_FREE_TRANSLATIONS:
            raise api_error(403, "TRIAL_EXHAUSTED", "체험 번역 3회를 모두 썼어요", "로그인하면 계속 쓸 수 있어요")
    src, tgt = await _codes(db, req.src_group_ids), await _codes(db, req.tgt_group_ids)
    owner = translate_service.Owner(
        user_id=who.user.id if who.user else None,
        trial_token=who.trial_token,
        save_original=bool(who.user and who.user.save_original),
    )
    chips = {"relation": req.relation, "situation": req.situation, "mood": req.mood}
    if req.stream:

        async def events() -> AsyncIterator[dict[str, str]]:
            try:
                async for ev, data in translate_service.translate_stream(
                    db, req.text, src, tgt, req.input_mode, owner, llm=llm, embedder=embedder, chips=chips
                ):
                    yield {"event": ev, "data": json.dumps(data, ensure_ascii=False)}
            except ValueError as e:
                yield {
                    "event": "error",
                    "data": json.dumps({"code": "VALIDATION_ERROR", "message": str(e)}, ensure_ascii=False),
                }

        return EventSourceResponse(events(), ping=15)
    try:
        o = await translate_service.translate(
            db, req.text, src, tgt, req.input_mode, owner, llm=llm, embedder=embedder, chips=chips
        )
    except ValueError as e:
        raise api_error(400, "VALIDATION_ERROR", str(e)) from e
    return Envelope(data=o.result, error=o.error)


@router.get("/translate/{tid}")
async def get_translation(
    tid: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[TranslateResult]:
    try:
        row = await db.get(Translation, translate_service.parse_id(tid))
    except ValueError as e:
        raise api_error(400, "VALIDATION_ERROR", str(e)) from e
    if row is None or row.user_id != user.id:
        raise api_error(404, "NOT_FOUND", "번역을 찾을 수 없어요")
    o = row.output or {}
    return Envelope(
        data=TranslateResult(
            id=f"tr_{row.id}",
            phrase=o.get("phrase", ""),
            meaning=o.get("meaning", ""),
            mood=o.get("mood", "중립"),
            register=o.get("register", ""),
            foreign=o.get("foreign", {}),
            context_hint=o.get("context_hint", ""),
            confidence=row.confidence,
            sources=[SourceRef(**x) for x in o.get("sources", [])],
            gloss_regenerated=row.gloss_regenerated,
            answered_by=o.get("path", "llm"),
        )
    )


@router.post("/translate/{tid}/save", status_code=202)
async def save(
    tid: str, background: BackgroundTasks, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[SaveOut]:
    try:
        out = await card_service.save_for_user(db, translate_service.parse_id(tid), user)
    except ValueError as e:
        raise api_error(400, "VALIDATION_ERROR", str(e)) from e
    except card_service.NotFound as e:
        raise api_error(404, "NOT_FOUND", str(e)) from e
    if out.new_job:
        background.add_task(jobs.run, out.job_id)
    return Envelope(data=out)
