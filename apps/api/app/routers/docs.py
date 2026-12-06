"""문서 읽기 (11주차 피벗, ADR-015): 서류 넣기(R1) · 점검(R2) · 기한(R3) · 계측. 개발명세서 부록 v1.5.

서류 용어('용어' 탭, ADR-016): 분석 응답의 terms · 용어 사전 · 내 서류의 용어. 부록 v1.6.
서명 전에 볼 것(유저테스트 2026-11-28): 유형별 체크리스트 GET /docs/types. 부록 v1.8.
원문과 번역을 함께(유저테스트 R4, ADR-019): 발췌 번역 POST /docs/translate. 부록 v1.9."""

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import ocr
from app.ai.llm import LLM, get_llm
from app.auth_deps import Principal, current_user, user_or_trial
from app.db import get_db
from app.errors import api_error
from app.models import User
from app.schemas import (
    DeadlineHome,
    DeadlineOut,
    DeadlinePatch,
    DocAnalyzeIn,
    DocGuideOut,
    DocListItem,
    DocOut,
    DocQaIn,
    DocQaOut,
    DocSampleOut,
    DocTermsOut,
    DocTranslateIn,
    DocTranslateOut,
    Envelope,
    EventIn,
    ExtractOut,
    GlossaryOut,
    MetricsOut,
    OkOut,
    SeasonAddIn,
)
from app.services import deadline_service, doc_service, event_service, ratelimit
from app.settings import get_settings

router = APIRouter(tags=["docs"])


def _limit(bucket: str, who: Principal, member_per_hour: int, what: str) -> None:
    """회원은 시간당, 비회원 체험은 하루 TRIAL_DOCS_PER_DAY 회 (넘으면 로그인 안내)."""
    s = get_settings()
    try:
        if who.user is None:
            ratelimit.check(f"{bucket}_trial", who.key, s.TRIAL_DOCS_PER_DAY, 86400)
        else:
            ratelimit.check(bucket, who.key, member_per_hour, 3600)
    except ratelimit.RateLimited as e:
        if who.user is None:
            raise api_error(
                403,
                "TRIAL_EXHAUSTED",
                f"체험은 하루 {s.TRIAL_DOCS_PER_DAY // 2}건까지예요",
                "로그인하면 기한 카드를 저장하고 알림을 받을 수 있어요",
            ) from e
        raise api_error(
            429,
            "RATE_LIMITED",
            f"{what}이 너무 잦아요. 잠시 후 다시 해 주세요",
            headers={"Retry-After": str(e.retry_after)},
        ) from e


@router.get("/docs/samples")
async def samples(_who: Principal = Depends(user_or_trial)) -> Envelope[list[DocSampleOut]]:
    """가상 예시 문서 7종 (날짜는 오늘 기준으로 채워 준다)."""
    return Envelope(data=doc_service.sample_list())


@router.get("/docs/types")
async def doc_types(_who: Principal = Depends(user_or_trial)) -> Envelope[DocGuideOut]:
    """문서 유형 7종과 유형마다 서명·납부 전에 볼 것 — 서류를 넣기 전에도 볼 수 있다. 점검 규칙 수도 함께."""
    return Envelope(data=doc_service.guide_out())


@router.get("/docs/glossary")
async def glossary(
    lang: str = Query(default="ko", max_length=8), _who: Principal = Depends(user_or_trial)
) -> Envelope[GlossaryOut]:
    """서류 용어 사전 전체 — 사람이 쓴 뜻풀이(LLM 0회 · 전문가 검수 전). 한국어가 아니면 영어 문안."""
    return Envelope(data=doc_service.glossary_out(lang))


@router.get("/docs/terms")
async def my_terms(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[list[DocTermsOut]]:
    """내 서류마다 그 서류에 나온 용어 (코드·횟수·조항). 문장은 서버에 없다 — 서류를 넣은 기기가 보관한다."""
    return Envelope(data=await doc_service.my_terms(db, user))


@router.post("/docs/extract")
async def extract(file: UploadFile = File(...), who: Principal = Depends(user_or_trial)) -> Envelope[ExtractOut]:
    """사진·PDF → 글자. 저장하지 않는다. 화면은 인식 결과를 보여 주고 고칠 수 있게 한 뒤 /docs/analyze 를 부른다."""
    s = get_settings()
    _limit("ocr", who, s.RATE_OCR_PER_HOUR, "글자 인식")
    data = await file.read(s.OCR_MAX_BYTES + 1)
    try:
        r = await ocr.extract(data, file.filename or "")
    except ocr.OcrUnsupported as e:
        raise api_error(
            501, "OCR_UNSUPPORTED", "이 서버는 사진에서 글자를 읽지 못해요", "서류 내용을 붙여넣거나 말로 입력해 주세요"
        ) from e
    except ocr.OcrError as e:
        raise api_error(413 if "너무 커요" in str(e) else 400, "VALIDATION_ERROR", str(e), "file") from e
    return Envelope(
        data=ExtractOut(text=r.text, pages=r.pages, method=r.method, confidence=r.confidence, warnings=r.warnings)
    )


@router.post("/docs/analyze")
async def analyze(
    body: DocAnalyzeIn,
    who: Principal = Depends(user_or_trial),
    db: AsyncSession = Depends(get_db),
    llm: LLM = Depends(get_llm),
) -> Envelope[DocOut]:
    """문서 점검. 회원은 결과를 저장(원문은 원문 저장을 켠 경우만), 비회원 체험은 저장 없이 결과만."""
    _limit("docs", who, get_settings().RATE_DOCS_PER_HOUR, "문서 점검")
    return Envelope(data=await doc_service.analyze(db, who, body, llm))


@router.post("/docs/qa")
async def qa(
    body: DocQaIn,
    who: Principal = Depends(user_or_trial),
    db: AsyncSession = Depends(get_db),
    llm: LLM = Depends(get_llm),
) -> Envelope[DocQaOut]:
    """문서에 근거한 질문 답변(타이핑·음성). 인용이 원문에서 확인되지 않으면 답하지 않고 관련 원문만 돌려준다."""
    _limit("docs", who, get_settings().RATE_DOCS_PER_HOUR, "질문")
    return Envelope(data=await doc_service.qa(db, body, llm))


@router.post("/docs/translate")
async def translate(
    body: DocTranslateIn,
    who: Principal = Depends(user_or_trial),
    db: AsyncSession = Depends(get_db),
    llm: LLM = Depends(get_llm),
) -> Envelope[DocTranslateOut]:
    """발췌 번역 — 원문 아래에 고른 언어의 번역을 함께 보여 준다(유저테스트 R4). 발췌도 번역도 저장하지 않는다.
    숫자·날짜·금액·부정 표현이 원문과 같은 번역만 낸다(나머지는 reason=mismatch 로 원문만). 한도는 점검과 따로."""
    return Envelope(data=await doc_service.translate(db, who, body, llm))


@router.get("/docs")
async def list_docs(
    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[list[DocListItem]]:
    return Envelope(data=await doc_service.list_docs(db, user))


@router.get("/docs/{doc_id}")
async def get_doc(
    doc_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db), llm: LLM = Depends(get_llm)
) -> Envelope[DocOut]:
    return Envelope(data=await doc_service.get(db, user, doc_id, llm))


@router.delete("/docs/{doc_id}")
async def delete_doc(
    doc_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[OkOut]:
    """문서를 지우면 위험 신호·기한도 함께 지워진다."""
    await doc_service.remove(db, user, doc_id)
    return Envelope(data=OkOut())


# ---------- 기한 (R3) ----------
@router.get("/deadlines")
async def deadlines(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Envelope[DeadlineHome]:
    return Envelope(data=await deadline_service.home(db, user))


@router.patch("/deadlines/{deadline_id}")
async def patch_deadline(
    deadline_id: int, body: DeadlinePatch, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[DeadlineOut]:
    """완료·스누즈(상태의 주인은 서버)·원문 확인·날짜 수정·기준일 재계산."""
    return Envelope(data=await deadline_service.patch(db, user, deadline_id, body))


@router.post("/deadlines/season")
async def add_season(
    body: SeasonAddIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[DeadlineOut]:
    """시즌 일정(사업주 B)을 내 기한에 넣는다."""
    return Envelope(data=await deadline_service.add_season(db, user, body.code))


# ---------- 계측 (MVP2) ----------
@router.post("/events")
async def event(
    body: EventIn, who: Principal = Depends(user_or_trial), db: AsyncSession = Depends(get_db)
) -> Envelope[OkOut]:
    try:
        ratelimit.check("events", who.key, 240, 3600)
    except ratelimit.RateLimited:
        return Envelope(data=OkOut())  # 계측은 조용히 버린다
    await event_service.record(db, who, body.name, body.props)
    await db.commit()
    return Envelope(data=OkOut())


@router.get("/admin/metrics")
async def metrics(
    days: int = Query(default=30, ge=1, le=180), user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> Envelope[MetricsOut]:
    if not user.is_team:
        raise api_error(403, "FORBIDDEN", "팀 계정만 볼 수 있어요")
    return Envelope(data=await event_service.metrics(db, days))
