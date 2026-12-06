"""단어 조회 (ADR-011): GET /lookup, POST /lookup/save. 문장 번역 LLM 호출 없음."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, get_llm
from app.auth_deps import Principal, current_user, user_or_trial
from app.db import get_db
from app.errors import api_error
from app.models import User
from app.schemas import Envelope, LookupOut, LookupSaveIn, LookupSaveOut
from app.services import lookup_service, ratelimit
from app.settings import get_settings

router = APIRouter(tags=["lookup"])


@router.get("/lookup")
async def lookup(
    q: str = Query(min_length=1, max_length=80),
    my: list[str] = Query(default=[], description="내 집단 코드(조직 먼저)"),
    bg: list[str] = Query(default=[], description="이전 조직·세대 (비교 우선)"),
    safe: bool = Query(default=True, description="수위 높은 표현(욕설·성적 표현·멸칭) 예문 가리기"),
    who: Principal = Depends(user_or_trial),
    db: AsyncSession = Depends(get_db),
    llm: LLM = Depends(get_llm),
) -> Envelope[LookupOut]:
    s = get_settings()
    try:
        ratelimit.check("translate", who.key, s.RATE_TRANSLATE_PER_MIN, 60)
    except ratelimit.RateLimited as e:
        raise api_error(
            429, "RATE_LIMITED", "조회는 1분에 30번까지예요", headers={"Retry-After": str(e.retry_after)}
        ) from e
    if not my and who.user is not None:
        my = list(who.user.my_groups or [])
        bg = bg or [c for c in (who.user.target_groups or []) if c not in my]
    try:
        return Envelope(data=await lookup_service.lookup(db, q, my, bg, llm=llm, safe=safe))
    except ValueError as e:
        raise api_error(400, "VALIDATION_ERROR", str(e), "q") from e


@router.post("/lookup/save")
async def save(
    body: LookupSaveIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[LookupSaveOut]:
    try:
        return Envelope(data=await lookup_service.save(db, user, body))
    except ValueError as e:
        raise api_error(400, "VALIDATION_ERROR", str(e), "my_group") from e
