"""커뮤니티·레벨 (6.5, CR-10~13). 질문자 신원은 어떤 응답에도 넣지 않는다 (A3, LOS-4, ADR-004)."""

import json
import logging
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, LLMError
from app.ai.prompts import render
from app.errors import api_error
from app.models import (
    Answer,
    AnswerReport,
    Equivalent,
    Example,
    Group,
    LevelEvent,
    Question,
    QuestionRoute,
    Sense,
    SlangTerm,
    User,
)
from app.schemas import AdoptOut, AiAnswer, AnswererOut, AnswerOut, QuestionListItem, QuestionOut, TermOut
from app.services import budget, group_service, jobs, level_service, notify_service, ratelimit
from app.services.textnorm import nospace
from app.settings import get_settings

log = logging.getLogger("alss.community")

# --- 마스킹: 이름·호칭·닉네임·전화·긴 숫자 (질문은 문장 한 줄만, 2장 보안 경계) ---
_MASKS = [
    (re.compile(r"@[\w.\-가-힣]+"), "@○○"),
    (re.compile(r"\b\d{2,3}[-. ]?\d{3,4}[-. ]?\d{4}\b"), "###-####-####"),
    (
        re.compile(
            r"[가-힣]{1,4}\s?(님|씨|대리님?|과장님?|팀장님?|부장님?|차장님?|사원|선배님?|후배|실장님?|이사님?)(?=[\s,.!?이가은는을를의께도]|$)"
        ),
        r"○○\1",
    ),
    (re.compile(r"\d{3,}"), "###"),
]
_QUOTED = re.compile(r"['‘\"“]([^'’\"”]{1,30})['’\"”]")


def mask(text: str) -> str:
    out = text
    for pat, rep in _MASKS:
        out = pat.sub(rep, out)
    return out.strip()


def extract_term(text: str) -> str | None:
    """질문 대상 표현 (ADR-004): 따옴표 안 → 없으면 None (LLM 잠정 답의 term으로 채움). 첫 어절 추측은 하지 않는다."""
    m = _QUOTED.search(text)
    if m:
        return " ".join(m.group(1).split())
    return None


def _ai_label(conf: float) -> str:
    return "높음" if conf >= 0.7 else "낮음"


async def _asker_other_gen(db: AsyncSession, asker: User, group: Group) -> Group | None:
    """'사용자 집단 말로' 옮길 세대: 질문 집단과 다른 질문자 세대 (내 세대 → 상대 세대 순)."""
    groups = await group_service.by_code(db)
    for c in list(asker.my_groups or []) + list(asker.target_groups or []):
        g = groups.get(c)
        if g is not None and g.axis == "gen" and g.id != group.id:
            return g
    return None


async def _provisional(
    db: AsyncSession, llm: LLM, q: Question, asker: User, group: Group, dict_hint: TermOut | None
) -> None:
    if not llm.enabled or await budget.exceeded(db):  # 예산 초과면 잠정 답 없이 사람에게만
        return
    s = get_settings()
    usage: dict[str, int] = {}
    other = await _asker_other_gen(db, asker, group)
    my = other.label if other else "사용자"
    try:
        raw = await llm.complete_json(
            render(
                "provisional",
                question=q.text,
                target_group=group.label,
                my_group=my,
                dict_hits=json.dumps(dict_hint.model_dump(), ensure_ascii=False) if dict_hint else "none",
            ),
            name="provisional",
            timeout=s.PROVISIONAL_TIMEOUT_S,
            temperature=0.2,
            max_tokens=250,
            usage=usage,
        )
    except LLMError:
        return
    finally:
        await budget.record(db, usage.get("in", 0), usage.get("out", 0))
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    ai = AiAnswer(
        known=bool(raw.get("known")),
        meaning=str(raw.get("meaning") or "")[:200],
        origin=str(raw.get("origin") or "")[:200],
        as_my_group=str(raw.get("as_my_group") or "")[:200],
        confidence=conf,
        label=_ai_label(conf),  # type: ignore[arg-type]
    )
    q.ai_answer, q.ai_confidence = ai.model_dump(), conf
    t = " ".join(str(raw.get("term") or "").split())
    if not q.term and 2 <= len(t) <= 20 and nospace(t) in nospace(q.text):  # 질문에 실제로 있는 표현만
        q.term = t


async def _route(db: AsyncSession, q: Question, group: Group, asker_id: int) -> list[int]:
    """대상 집단 Lv≥1 회원 중 최근 7일 활동·채택 상위 3명, 없으면 팀 계정 (콜드 스타트)."""
    n = get_settings().COMMUNITY_ROUTE_N
    since = datetime.now(UTC) - timedelta(days=7)
    certified = select(LevelEvent.user_id).where(LevelEvent.group_id == group.id, LevelEvent.reason == "certified")
    activity = (
        select(Answer.answerer_id, func.count().label("n"), func.sum(case((Answer.adopted, 1), else_=0)).label("a"))
        .where(Answer.created_at >= since)
        .group_by(Answer.answerer_id)
        .subquery()
    )
    q_users = (
        select(User)
        .outerjoin(activity, activity.c.answerer_id == User.id)
        .where(User.id.in_(certified), User.id != asker_id, User.is_team.is_(False))
        .order_by(func.coalesce(activity.c.a, 0).desc(), func.coalesce(activity.c.n, 0).desc(), User.id)
    )
    picked = [u for u in (await db.execute(q_users)).scalars() if not level_service.suspended(u, group.code)][:n]
    if len(picked) < n:
        team = (
            await db.execute(select(User).where(User.is_team.is_(True), User.id != asker_id).order_by(User.id))
        ).scalars()
        picked += [u for u in team if u not in picked][: n - len(picked)]
    for u in picked:
        db.add(QuestionRoute(question_id=q.id, answerer_id=u.id))
        await notify_service.notify(
            db, u.id, "routed", f"{group.label} 말 질문이 도착했어요: {q.text[:60]}", {"question_id": q.id}
        )
    return [u.id for u in picked]


async def _dict_hit(db: AsyncSession, term: str | None, group: Group) -> TermOut | None:
    if not term:
        return None
    row = (
        await db.execute(
            select(SlangTerm, Sense)
            .join(Sense, Sense.term_id == SlangTerm.id)
            .where(
                func.replace(SlangTerm.surface, " ", "") == nospace(term),
                Sense.group_id == group.id,
                SlangTerm.status.in_(("seed", "verified")),
            )
        )
    ).first()
    if not row:
        return None
    t, s = row
    return TermOut(term_id=t.id, term=t.surface, meaning=s.meaning, group=group.code, status=t.status)


async def create_question(db: AsyncSession, user: User, text: str, target_group_id: int, *, llm: LLM) -> QuestionOut:
    s = get_settings()
    try:
        ratelimit.check("question", f"u{user.id}", s.RATE_QUESTIONS_PER_DAY, 86400)
    except ratelimit.RateLimited as e:
        raise api_error(
            429, "RATE_LIMITED", "질문은 하루 10번까지예요", headers={"Retry-After": str(e.retry_after)}
        ) from e
    group = await db.get(Group, target_group_id)
    if group is None:
        raise api_error(400, "VALIDATION_ERROR", "알 수 없는 집단이에요", "target_group_id")
    masked = mask(text)
    term = extract_term(masked)
    q = Question(asker_id=user.id, text=masked, term=term, target_group_id=group.id, status="open")
    db.add(q)
    await db.flush()
    hit = await _dict_hit(db, term, group)
    if hit:  # 이미 사전에 있으면 라우팅하지 않는다
        q.status = "answered"
        q.ai_answer = AiAnswer(known=True, meaning=hit.meaning, confidence=1.0, label="높음").model_dump()
        q.ai_confidence = 1.0
    else:
        await _provisional(db, llm, q, user, group, None)
        await _route(db, q, group, user.id)
    await db.commit()
    log.info(json.dumps({"event": "question", "id": q.id, "group": group.code, "in_dict": bool(hit)}))
    return await get_question(db, user, q.id, in_dictionary=hit)


async def can_report(db: AsyncSession, viewer: User, q: Question) -> bool:
    """신고 자격 (ADR-006): 질문자, 그 집단 인증 회원(퀴즈 통과·채택), 팀 계정."""
    return (
        viewer.is_team
        or q.asker_id == viewer.id
        or q.target_group_id in await level_service.certified_groups(db, viewer.id)
    )


async def _answer_out(
    db: AsyncSession, a: Answer, q: Question, group: Group, viewer: User, users: dict[int, User]
) -> AnswerOut:
    au = users[a.answerer_id]
    reported = await db.get(AnswerReport, (a.id, viewer.id)) is not None
    return AnswerOut(
        id=a.id,
        text=a.text,
        answerer=AnswererOut(
            nickname=au.nickname,
            level=await level_service.level_of(db, au, group),
            certified=group.code in (au.certified or {}),
            team=au.is_team,
        ),
        adopted=a.adopted,
        created_at=a.created_at,
        is_mine=a.answerer_id == viewer.id,
        can_adopt=q.asker_id == viewer.id and q.status != "adopted",
        can_report=a.answerer_id != viewer.id and not reported and await can_report(db, viewer, q),
    )


async def get_question(db: AsyncSession, viewer: User, qid: int, in_dictionary: TermOut | None = None) -> QuestionOut:
    q = await db.get(Question, qid)
    if q is None:
        raise api_error(404, "NOT_FOUND", "질문을 찾을 수 없어요")
    group = await db.get(Group, q.target_group_id)
    assert group is not None
    route = await db.get(QuestionRoute, (q.id, viewer.id))
    if route and route.seen_at is None:
        route.seen_at = func.now()
        await db.commit()
    answers = list(
        (
            await db.execute(
                select(Answer).where(Answer.question_id == q.id).order_by(Answer.adopted.desc(), Answer.id)
            )
        ).scalars()
    )
    users = {
        u.id: u
        for u in (await db.execute(select(User).where(User.id.in_([a.answerer_id for a in answers] or [0])))).scalars()
    }
    return QuestionOut(
        id=q.id,
        text=q.text,
        term=q.term,
        target_group=group.code,
        status=q.status,
        ai_answer=AiAnswer(**q.ai_answer) if q.ai_answer else None,
        in_dictionary=in_dictionary,
        is_mine=q.asker_id == viewer.id,
        created_at=q.created_at,
        answers=[await _answer_out(db, a, q, group, viewer, users) for a in answers],
    )


async def list_questions(db: AsyncSession, viewer: User, scope: str) -> list[QuestionListItem]:
    base = select(Question)
    if scope == "mine":
        base = base.where(Question.asker_id == viewer.id)
    elif scope == "inbox":
        base = base.join(
            QuestionRoute, and_(QuestionRoute.question_id == Question.id, QuestionRoute.answerer_id == viewer.id)
        )
    else:  # open: 내가 답할 수 있는 집단의 열린 질문
        certs = await level_service.certified_groups(db, viewer.id)
        base = base.where(Question.status.in_(("open", "answered")), Question.target_group_id.in_(certs or {0}))
    qs = list((await db.execute(base.order_by(Question.id.desc()).limit(50))).scalars())
    counts = dict(
        (
            await db.execute(
                select(Answer.question_id, func.count())
                .where(Answer.question_id.in_([q.id for q in qs] or [0]))
                .group_by(Answer.question_id)
            )
        ).all()
    )
    groups = {g.id: g for g in await group_service.list_groups(db)}
    return [
        QuestionListItem(
            id=q.id,
            text=q.text,
            target_group=groups[q.target_group_id].code,
            status=q.status,
            answers=int(counts.get(q.id, 0)),
            is_mine=q.asker_id == viewer.id,
            created_at=q.created_at,
        )
        for q in qs
    ]


async def post_answer(db: AsyncSession, user: User, qid: int, text: str) -> AnswerOut:
    q = await db.get(Question, qid)
    if q is None:
        raise api_error(404, "NOT_FOUND", "질문을 찾을 수 없어요")
    group = await db.get(Group, q.target_group_id)
    assert group is not None
    if q.asker_id == user.id:
        raise api_error(403, "FORBIDDEN", "내 질문에는 답할 수 없어요")
    if q.status in ("adopted", "closed"):
        raise api_error(409, "QUESTION_CLOSED", "이미 채택이 끝난 질문이에요")
    if level_service.suspended(user, group.code):
        raise api_error(403, "NOT_ELIGIBLE_ANSWERER", "신고 누적으로 이 집단 답변이 잠시 정지됐어요")
    if await level_service.level_of(db, user, group) < 1:
        raise api_error(
            403,
            "NOT_ELIGIBLE_ANSWERER",
            f"{group.label} 레벨 인증이 필요해요",
            "마이페이지에서 인증 퀴즈를 풀어 주세요",
        )
    a = Answer(question_id=q.id, answerer_id=user.id, text=text.strip())
    db.add(a)
    if q.status == "open":
        q.status = "answered"
    await db.flush()
    await notify_service.notify(db, q.asker_id, "answer", "내 질문에 답변이 도착했어요", {"question_id": q.id})
    await db.commit()
    return await _answer_out(db, a, q, group, user, {user.id: user})


async def adopt(db: AsyncSession, user: User, answer_id: int) -> tuple[AdoptOut, int | None]:
    """채택. (결과, 임베딩 작업 id) — 작업은 라우터가 BackgroundTasks로 돌린다."""
    a = await db.get(Answer, answer_id)
    if a is None:
        raise api_error(404, "NOT_FOUND", "답변을 찾을 수 없어요")
    # 동시 채택 방지: 질문 행 잠금
    q = (await db.execute(select(Question).where(Question.id == a.question_id).with_for_update())).scalar_one()
    if q.asker_id != user.id:
        raise api_error(403, "FORBIDDEN", "질문한 사람만 채택할 수 있어요")
    if q.status == "adopted":
        raise api_error(409, "ALREADY_ADOPTED", "이미 채택한 질문이에요")
    group = await db.get(Group, q.target_group_id)
    answerer = await db.get(User, a.answerer_id)
    assert group is not None and answerer is not None
    reward = int(await level_service.setting(db, "reward_per_adopt"))

    # 한 트랜잭션: 채택 → 레벨 → 사전(verified) → 임베딩 작업 → 알림
    a.adopted, a.adopted_at, q.status = True, datetime.now(UTC), "adopted"
    await level_service.add_event(db, answerer.id, group.id, reward, "adopted", a.id)
    if group.code not in (answerer.certified or {}):
        answerer.certified = {**(answerer.certified or {}), group.code: datetime.now(UTC).isoformat()}
    entry_id = await _to_dictionary(db, q, a, group, answerer, user)
    job_id = (await jobs.enqueue(db, "embed", {"term_id": entry_id}, None)).id if entry_id else None
    await notify_service.notify(db, answerer.id, "adopted", f"답변이 채택됐어요 (+{reward}점)", {"question_id": q.id})
    await db.commit()
    log.info(json.dumps({"event": "adopt", "answer": a.id, "entry": entry_id}))
    users = {answerer.id: answerer}
    out = AdoptOut(answer=await _answer_out(db, a, q, group, user, users), dictionary_entry_id=entry_id, reward=reward)
    return out, job_id


async def _to_dictionary(
    db: AsyncSession, q: Question, a: Answer, group: Group, answerer: User, asker: User
) -> int | None:
    """채택 답변 → sense verified + 등가 표현 + 예문 (CR-13)."""
    if not q.term:
        return None
    term = (
        await db.execute(select(SlangTerm).where(func.replace(SlangTerm.surface, " ", "") == nospace(q.term)))
    ).scalar_one_or_none()
    if term is None:
        term = SlangTerm(surface=q.term, variants=[], status="verified", source="community")
        db.add(term)
        await db.flush()
    elif term.status == "deprecated":
        return None  # 같은 집단 검증에서 '뜻 다름'으로 내린 말은 채택만으로 되살리지 않는다
    was_candidate = term.status == "ai_candidate"
    if was_candidate:
        term.status, term.source = "verified", "community"
    sense = (
        await db.execute(select(Sense).where(Sense.term_id == term.id, Sense.group_id == group.id))
    ).scalar_one_or_none()
    # 뜻·등가 표현은 사람이 채택한 답에서 (AI 잠정 답은 검증된 내용이 아니다, QA2-4②)
    meaning = _first_sentence(a.text)
    if sense is None:
        sense = Sense(term_id=term.id, group_id=group.id, meaning=meaning, register="중립", polarity=0, confidence=0.8)
        db.add(sense)
        await db.flush()
        sense.verified_by, sense.verified_at = answerer.id, datetime.now(UTC)
    elif was_candidate:
        # 후보(AI·사용자 저장)였던 뜻은 채택된 사람 답으로 바꾸고 검증 처리
        sense.meaning = meaning
        sense.verified_by, sense.verified_at = answerer.id, datetime.now(UTC)
    # 시드·이미 검증된 뜻은 덮어쓰지 않는다 — 채택은 근거(evidence)·예문·명시된 등가 표현만 보탠다 (QA2 재검증 2)
    sense.evidence_count = (sense.evidence_count or 0) + 1
    other = await _asker_other_gen(db, asker, group)
    eq = _quoted_equivalent(a.text, q.term)  # 답변 속 '…' 표현 (예: 50대 말로는 '전화위복이네')
    if eq and other is not None:
        db.add(Equivalent(sense_id=sense.id, target_group_id=other.id, phrase=eq[:200], adopted_count=1))
    if nospace(q.term) in nospace(a.text):
        db.add(Example(sense_id=sense.id, text=a.text[:200], situation="커뮤니티 채택 답변", source="community"))
    return term.id


_AFFIRM = re.compile(r"^(맞아요|맞습니다|네|넵|응|그쵸|그렇죠|아뇨|아니요)[.!~ ]*$")
_SAID_AS = re.compile(r"말로(?:는|도|하면)?\s*['‘\"“]([^'’\"”]{1,40})['’\"”]")


def _first_sentence(text: str) -> str:
    """채택 답의 뜻: '맞아요.' 같은 맞장구는 건너뛰고 첫 실질 문장 (120자)."""
    t = " ".join(text.split())
    parts = [p.strip() for p in re.split(r"(?<=[.!?。])\s+", t) if p.strip()]
    for p in parts:
        if not _AFFIRM.match(p) and len(p) >= 4:
            return p[:120]
    return t[:120]


def _quoted_equivalent(text: str, term: str) -> str | None:
    """답에 '…말로는 '전화위복이네''처럼 명시한 상대 집단 표현만 등가 표현으로 (추측하지 않는다)."""
    m = _SAID_AS.search(text)
    if m:
        cand = " ".join(m.group(1).split())
        if cand and nospace(cand) != nospace(term):
            return cand
    return None


async def report(db: AsyncSession, user: User, answer_id: int, reason: str) -> None:
    a = await db.get(Answer, answer_id)
    if a is None:
        raise api_error(404, "NOT_FOUND", "답변을 찾을 수 없어요")
    if a.answerer_id == user.id:
        raise api_error(403, "FORBIDDEN", "내 답변은 신고할 수 없어요")
    if await db.get(AnswerReport, (a.id, user.id)):
        raise api_error(409, "ALREADY_REPORTED", "이미 신고한 답변이에요")
    q0 = await db.get(Question, a.question_id)
    assert q0 is not None
    if not await can_report(db, user, q0):  # 아무 계정 3개로 답변자를 정지시키지 못하게 (QA2-10)
        raise api_error(403, "FORBIDDEN", "질문한 사람이나 그 집단 인증 회원만 신고할 수 있어요")
    db.add(AnswerReport(answer_id=a.id, reporter_id=user.id, reason=reason[:200]))
    a.report_count += 1
    threshold = int(await level_service.setting(db, "report_suspend_threshold"))
    if a.report_count == threshold:  # 신고 확정: −20, 그 집단 답변 30일 정지
        q = await db.get(Question, a.question_id)
        group = await db.get(Group, q.target_group_id) if q else None
        answerer = await db.get(User, a.answerer_id)
        if group and answerer:
            await level_service.add_event(
                db, answerer.id, group.id, int(await level_service.setting(db, "report_penalty")), "reported", a.id
            )
            days = int(await level_service.setting(db, "suspend_days"))
            until = (datetime.now(UTC) + timedelta(days=days)).isoformat()
            answerer.suspended_until = {**(answerer.suspended_until or {}), group.code: until}
            await notify_service.notify(
                db, answerer.id, "system", f"신고가 누적돼 {group.label} 답변이 {days}일 정지됐어요", {}
            )
    await db.commit()
