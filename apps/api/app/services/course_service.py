"""학습 홈·코스·세션 (ADR-012): 우리 조직 말을 '출근 n일차 코스'로 익히고 적응 지수로 졸업까지 본다.

(learn_service는 ADR-010 즉시 학습 — 이름이 비슷하지만 다른 모듈.)
- 홈: 적응 지수(익힌 표현/조직 사전) + 이 속도면 졸업까지 n일, 주간 학습 점,
  오늘의 말(+ '오늘 써 봤어요' 미션), 코스 목록(주제별 출근 n일차 + 특별 코스 '같은 말, 다른 뜻'),
  복습함, 졸업 시험 열림 여부.
- 세션: today(오늘의 카드) / course(코스 한 바퀴: 새 표현 → 새 퀴즈 종류 → 복습) /
  review(틀린 카드) / exam(졸업 시험 10문).
  카드는 사용자별 (front, question)로 한 번만 만든다. 복습 기록은 기존 POST /cards/{id}/review 그대로.
LLM 호출 없음. 게이미피케이션은 연속일·진도·적응 지수까지만(ADR-011 §6).
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Card, Review, User
from app.schemas import (
    CardOut,
    CourseDetail,
    CourseOut,
    CourseTerm,
    LearnHome,
    OtherMeaning,
    SessionOut,
    UsedOut,
    WeekDay,
    WordOfDay,
)
from app.services import card_service, group_service, quiz_service, srs
from app.services.quiz_service import TermRow
from app.settings import get_settings

# 코스 순서 = 출근 n일차. 조직 사전에 있는 주제만 보인다
COURSE_ORDER = [
    "회의·소통",
    "일정·우선순위",
    "보고·문서",
    "코드·리뷰",
    "배포·장애",
    "기획·문서",
    "지표·실험",
    "영업·고객",
    "실적·목표",
    "사람·분위기",
]
COURSE_TITLE = {
    "회의·소통": "회의에서 살아남기",
    "일정·우선순위": "일정 말의 진짜 뜻",
    "보고·문서": "보고와 결재의 말",
    "코드·리뷰": "코드 리뷰 통역",
    "배포·장애": "배포 날의 말",
    "기획·문서": "기획서가 말하는 법",
    "지표·실험": "숫자 읽는 말",
    "영업·고객": "고객 앞에서 쓰는 말",
    "실적·목표": "숫자 맞추는 말",
    "사람·분위기": "팀 분위기 읽기",
}
CONTRAST = "같은 말 다른 뜻"  # 특별 코스: 다른 조직·세대에서 뜻이 다른 표현만
MISC = "그 외"
MASTER_INTERVAL = 2.0  # 두 번 연속 맞혀 복습 간격이 2일 이상이면 '익힘'
EXAM_SIZE = 10
EXAM_READY_FIT = 30  # 적응 지수 30% 이상이면 졸업 시험 열림
WEEKDAYS = "월화수목금토일"


class NotFound(Exception):
    pass


class Locked(Exception):
    """아직 열리지 않은 학습 방식 (졸업 시험 잠금 — 홈 표시와 같은 규칙을 서버도 지킨다, 10주차 D-02)."""


@dataclass
class TermState:
    kinds: set[str] = field(default_factory=set)
    cards: list[Card] = field(default_factory=list)

    @property
    def learned(self) -> bool:
        return any(c.correct_count > 0 for c in self.cards)

    @property
    def mastered(self) -> bool:
        return any(c.interval_days >= MASTER_INTERVAL and c.correct_count >= 2 for c in self.cards)

    @property
    def due(self) -> list[Card]:
        now = datetime.now(UTC)
        return [c for c in self.cards if c.due_at <= now]


def _org_codes(user: User, groups: dict) -> list[str]:
    return [c for c in (user.my_groups or []) if c in groups and groups[c].axis == "org"]


async def _user_cards(db: AsyncSession, user: User) -> list[Card]:
    return list((await db.execute(select(Card).where(Card.user_id == user.id).order_by(Card.id))).scalars())


def _states(pool: list[TermRow], cards: list[Card]) -> dict[int, TermState]:
    """표현(term_id)별 학습 상태. 예전 카드(extra 없음)는 앞면이 표현과 같으면 '뜻 고르기'로 센다."""
    by_surface = {r.surface: r.term_id for r in pool}
    st: dict[int, TermState] = {r.term_id: TermState() for r in pool}
    for c in cards:
        ex = c.extra or {}
        tid = ex.get("term_id") if isinstance(ex, dict) else None
        kind = str(ex.get("quiz") or "") if isinstance(ex, dict) else ""
        if tid is None:
            tid = by_surface.get(c.front)
            kind = kind or "meaning"
        if tid in st:
            st[tid].cards.append(c)
            if kind:
                st[tid].kinds.add(kind)
    return st


def _unique_terms(pool: list[TermRow]) -> list[TermRow]:
    """한 표현이 여러 조직 sense를 가지면(공통 회사말) 첫 조직(내 조직) 것 하나만."""
    seen: set[int] = set()
    out: list[TermRow] = []
    for r in pool:
        if r.term_id not in seen:
            seen.add(r.term_id)
            out.append(r)
    return out


def _course_terms(terms: list[TermRow], code: str) -> list[TermRow]:
    if code == CONTRAST:
        return [r for r in terms if r.others]
    if code == MISC:
        return [r for r in terms if r.topic not in COURSE_TITLE]
    return [r for r in terms if r.topic == code]


def _courses(terms: list[TermRow], st: dict[int, TermState]) -> list[CourseOut]:
    out: list[CourseOut] = []
    topics = [t for t in COURSE_ORDER if any(r.topic == t for r in terms)]
    if any(r.topic not in COURSE_TITLE for r in terms):
        topics.append(MISC)
    for i, t in enumerate(topics, start=1):
        rows = _course_terms(terms, t)
        out.append(
            CourseOut(
                code=t,
                title=COURSE_TITLE.get(t, "우리 조직 말 더 보기"),
                topic=t,
                day=i,
                total=len(rows),
                learned=sum(1 for r in rows if st[r.term_id].learned and not st[r.term_id].mastered),
                mastered=sum(1 for r in rows if st[r.term_id].mastered),
                due=sum(len(st[r.term_id].due) for r in rows),
            )
        )
    rows = _course_terms(terms, CONTRAST)
    if rows:
        out.append(
            CourseOut(
                code=CONTRAST,
                title="같은 말, 다른 뜻",
                topic=CONTRAST,
                day=len(topics) + 1,
                total=len(rows),
                learned=sum(1 for r in rows if st[r.term_id].learned and not st[r.term_id].mastered),
                mastered=sum(1 for r in rows if st[r.term_id].mastered),
                due=sum(len(st[r.term_id].due) for r in rows),
                special=True,
            )
        )
    return out


async def _week(db: AsyncSession, user: User) -> list[WeekDay]:
    now = datetime.now(UTC)
    since = now - timedelta(days=8)
    rows = (
        await db.execute(select(Review.answered_at).where(Review.user_id == user.id, Review.answered_at >= since))
    ).all()
    days = {srs.local_day(at) for (at,) in rows}
    today = srs.local_day(now)
    out: list[WeekDay] = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        out.append(WeekDay(day=WEEKDAYS[d.weekday()], date=d.isoformat(), done=d in days, today=d == today))
    return out


def _days_left(st: dict[int, TermState], remaining: int) -> int | None:
    """최근 7일에 익힌 표현 수로 속도를 재서 남은 표현을 다 익히는 데 걸릴 날."""
    if remaining <= 0:
        return 0
    since = datetime.now(UTC) - timedelta(days=7)
    recent = 0
    for s in st.values():
        if s.mastered and any(c.due_at - timedelta(days=c.interval_days) >= since for c in s.cards):
            recent += 1
    if recent <= 0:
        return None
    return max(1, math.ceil(remaining / (recent / 7)))


def _word_of_day(terms: list[TermRow], st: dict[int, TermState], org: str, today_reviews: set[int]) -> WordOfDay | None:
    """아직 못 익힌 표현 중 하나를 날짜별로 고정해 고른다 (예문·어감·다른 데서는이 있는 표현 우선)."""
    cands = [r for r in terms if not st[r.term_id].mastered] or terms
    if not cands:
        return None
    cands.sort(key=lambda r: (not r.examples, not r.nuance, not r.others, r.term_id))
    top = cands[: max(1, min(len(cands), 20))]
    seed = int(hashlib.sha1(f"{datetime.now(UTC).astimezone(srs.KST).date()}|{org}".encode()).hexdigest(), 16)
    r = top[seed % len(top)]
    ex = r.examples[0] if r.examples else ("", "")
    used = any(c.id in today_reviews for c in st[r.term_id].cards)
    return WordOfDay(
        term_id=r.term_id,
        surface=r.surface,
        meaning=r.meaning,
        nuance=r.nuance,
        register=r.register,
        example=ex[0],
        situation=ex[1],
        group=r.group,
        label=r.label,
        others=[OtherMeaning(label=group_service.short_label(o[0]), meaning=o[1]) for o in r.others[:3]],
        used_today=used,
    )


async def _today_reviewed_card_ids(db: AsyncSession, user: User) -> set[int]:
    now = datetime.now(UTC)
    rows = (
        await db.execute(
            select(Review.card_id, Review.answered_at).where(
                Review.user_id == user.id, Review.answered_at >= now - timedelta(days=2)
            )
        )
    ).all()
    today = srs.local_day(now)
    return {cid for cid, at in rows if srs.local_day(at) == today}


def _exam_ready(terms: list[TermRow], st: dict[int, TermState]) -> bool:
    """졸업 시험 열림 = 적응 지수 30% 이상 또는 익힌 표현 10개 이상. 홈 표시와 세션 생성이 같은 규칙을 쓴다."""
    total = len(terms)
    mastered = sum(1 for r in terms if st[r.term_id].mastered)
    fit = round(100 * mastered / total) if total else 0
    return total > 0 and (fit >= EXAM_READY_FIT or mastered >= EXAM_SIZE)


async def home(db: AsyncSession, user: User) -> LearnHome:
    s = get_settings()
    groups = await group_service.by_code(db)
    codes = _org_codes(user, groups)
    org = codes[0] if codes else ""
    pool = await quiz_service.load_pool(db, codes)
    terms = _unique_terms(pool)
    cards = await _user_cards(db, user)
    st = _states(pool, cards)
    done, streak = await card_service._progress(db, user)
    now = datetime.now(UTC)
    due = sum(1 for c in cards if c.due_at <= now + timedelta(hours=1))
    mastered = sum(1 for r in terms if st[r.term_id].mastered)
    learned = sum(1 for r in terms if st[r.term_id].learned and not st[r.term_id].mastered)
    total = len(terms)
    fit = round(100 * mastered / total) if total else 0
    today_ids = await _today_reviewed_card_ids(db, user)
    return LearnHome(
        org=org,
        org_label=group_service.short_label(groups[org].label) if org else "우리 조직",
        done=done,
        goal=s.CARDS_PER_DAY,
        streak=streak,
        due=due,
        total=total,
        learned=learned,
        mastered=mastered,
        fit=fit,
        days_left=_days_left(st, total - mastered) if total else None,
        week=await _week(db, user),
        word=_word_of_day(terms, st, org, today_ids) if terms else None,
        courses=_courses(terms, st),
        review_count=sum(1 for c in cards if c.lapses > 0 or c.wrong_count > c.correct_count),
        exam_ready=_exam_ready(terms, st),
    )


# 1단계(알아보기): 뜻 고르기·상황·빈칸 → 2단계(떠올리기): 눈치·같은 말 다른 뜻·말 고르기·우리 팀 말로는
RECOGNIZE = ("meaning", "scene", "cloze")
RECALL = ("vibe", "contrast", "reverse", "phrase")


def _next_kind(row: TermRow, state: TermState, slot: int = 0) -> str | None:
    """이 표현에 다음으로 낼 퀴즈 종류. 처음 보는 표현은 1단계 종류를 자리(slot)마다 돌려 가며 섞고,
    본 적 있는 표현은 아직 안 풀어 본 종류를 1단계 → 2단계 순으로. 다 풀었으면 None."""
    avail = row.kinds()
    if not state.kinds:
        first = [k for k in RECOGNIZE if k in avail] or avail
        return first[slot % len(first)]
    for k in (*RECOGNIZE, *RECALL):
        if k in avail and k not in state.kinds:
            return k
    return None


def _gen_gids(groups: dict) -> dict[str, int]:
    return {c: g.id for c, g in groups.items() if g.axis == "gen"}


async def _make(
    db: AsyncSession,
    user: User,
    row: TermRow,
    kind: str,
    pool: list[TermRow],
    state: TermState,
    gen_gids: dict[str, int],
) -> Card | None:
    card = quiz_service.build(row, kind, pool, user_id=user.id, gen_gids=gen_gids)
    if card is None:
        return None
    if any(c.front == card.front and c.question == card.question for c in state.cards):
        return None  # 같은 카드가 이미 있다
    db.add(card)
    state.cards.append(card)
    state.kinds.add(kind)
    return card


async def session(db: AsyncSession, user: User, mode: str, course: str | None, size: int) -> SessionOut:
    if mode == "today":
        t = await card_service.today(db, user)
        return SessionOut(mode=mode, title="오늘의 카드", course=None, cards=t.cards)
    groups = await group_service.by_code(db)
    codes = _org_codes(user, groups)
    pool = await quiz_service.load_pool(db, codes)
    terms = _unique_terms(pool)
    cards = await _user_cards(db, user)
    st = _states(pool, cards)
    gen_gids = _gen_gids(groups)
    picked: list[Card] = []
    title = ""

    if mode == "review":
        title = "틀린 카드 다시 보기"
        now = datetime.now(UTC)
        wrong = [c for c in cards if c.lapses > 0 or c.wrong_count > c.correct_count]
        wrong.sort(key=lambda c: (c.due_at > now, c.due_at))
        picked = wrong[:size]
    elif mode == "course":
        if not course:
            raise NotFound("코스를 골라 주세요")
        rows = _course_terms(terms, course)
        if not rows:
            raise NotFound("그 코스엔 아직 표현이 없어요")
        title = "같은 말, 다른 뜻" if course == CONTRAST else COURSE_TITLE.get(course, course)
        # 1) 아직 안 배운 표현 → 2) 새 퀴즈 종류 → 3) 기한 된 복습 → 4) 아무 카드. 매번 조금씩 다른 한 바퀴
        fresh = [r for r in rows if not st[r.term_id].cards]
        rest = [r for r in rows if st[r.term_id].cards]
        random.shuffle(rest)
        rest.sort(key=lambda r: (st[r.term_id].mastered, len(st[r.term_id].kinds)))
        for slot, r in enumerate(fresh + rest):
            if len(picked) >= size:
                break
            state = st[r.term_id]
            if course == CONTRAST and "contrast" not in state.kinds:
                kind: str | None = "contrast"
            else:
                kind = _next_kind(r, state, slot)
            card = await _make(db, user, r, kind, pool, state, gen_gids) if kind else None
            if card is None and state.cards:
                card = min(state.cards, key=lambda c: c.due_at)
            if card is not None and card not in picked:
                picked.append(card)
    elif mode == "exam":
        if not _exam_ready(terms, st):
            raise Locked("졸업 시험은 적응 지수 30% 또는 익힌 표현 10개부터 열려요")
        title = "졸업 시험"
        size = EXAM_SIZE
        rows = list(terms)
        random.shuffle(rows)
        rows.sort(key=lambda r: not st[r.term_id].learned)  # 배운 표현 먼저, 모자라면 새 표현
        for r in rows:
            if len(picked) >= size:
                break
            state = st[r.term_id]
            kinds = [k for k in r.kinds() if k != "meaning"] or ["meaning"]
            kind = random.choice(kinds)
            card = next((c for c in state.cards if (c.extra or {}).get("quiz") == kind), None)
            if card is None:
                card = await _make(db, user, r, kind, pool, state, gen_gids)
            if card is None and state.cards:
                card = state.cards[0]
            if card is not None:
                picked.append(card)
    else:
        raise NotFound("모르는 학습 방식이에요")
    await db.flush()
    await db.commit()
    groups_by_id = {g.id: g for g in groups.values()}
    return SessionOut(
        mode=mode,
        title=title,
        course=course if mode == "course" else None,
        cards=[card_service.to_out(c, groups_by_id) for c in picked],
    )


async def course_detail(db: AsyncSession, user: User, code: str) -> CourseDetail:
    groups = await group_service.by_code(db)
    pool = await quiz_service.load_pool(db, _org_codes(user, groups))
    terms = _unique_terms(pool)
    rows = _course_terms(terms, code)
    if not rows:
        raise NotFound("그 코스엔 아직 표현이 없어요")
    st = _states(pool, await _user_cards(db, user))
    courses = _courses(terms, st)
    me = next((c for c in courses if c.code == code), None)
    return CourseDetail(
        code=code,
        title=me.title if me else code,
        day=me.day if me else 0,
        total=len(rows),
        terms=[
            CourseTerm(
                term_id=r.term_id,
                surface=r.surface,
                meaning=r.meaning,
                status="mastered" if st[r.term_id].mastered else "learning" if st[r.term_id].learned else "new",
                kinds=len(st[r.term_id].kinds),
            )
            for r in rows
        ],
    )


async def used(db: AsyncSession, user: User, term_id: int) -> UsedOut:
    """'오늘의 말'을 오늘 실제로 써 봤다 → 그 표현의 뜻 카드에 정답 복습 1회 (하루 한 번). 진도·연속일에 들어간다."""
    groups = await group_service.by_code(db)
    pool = await quiz_service.load_pool(db, _org_codes(user, groups))
    row = next((r for r in pool if r.term_id == term_id), None)
    if row is None:
        raise NotFound("우리 조직 사전에 없는 말이에요")
    cards = await _user_cards(db, user)
    st = _states(pool, cards)
    state = st[row.term_id]
    today_ids = await _today_reviewed_card_ids(db, user)
    if any(c.id in today_ids for c in state.cards):
        done, streak = await card_service._progress(db, user)
        return UsedOut(done=done, streak=streak, already=True)
    card = next((c for c in state.cards if (c.extra or {}).get("quiz") in ("meaning", None)), None)
    if card is None:
        card = await _make(db, user, row, "meaning", pool, state, _gen_gids(groups))
        if card is None:
            raise NotFound("카드를 만들 재료가 모자라요")
        await db.flush()
    await db.commit()
    out = await card_service.review(db, user, card.id, True)
    return UsedOut(done=out.done, streak=out.streak, already=False)


def to_card_out(card: Card, groups_by_id: dict) -> CardOut:  # 테스트·다른 서비스용 얇은 별칭
    return card_service.to_out(card, groups_by_id)
