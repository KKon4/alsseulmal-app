"""마이페이지·설정 (CR-15), 레벨 인증 퀴즈 (ADR-003)."""

import random
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import api_error
from app.models import Answer, Card, Group, LevelEvent, Review, SavedItem, Sense, SlangTerm, User
from app.schemas import GroupPick, LevelOut, MeOut, MeStats, NotifySettings, QuizOut, QuizQuestion, QuizResult
from app.security import TokenError, create_token, decode_token
from app.services import group_service, level_service, srs

NOTIFY_KEYS = {
    "learn",
    "learn_time",
    "transcribe",
    "answer",
    "os",
    "snooze_until",
    "deadline",
    "deadline_time",
    "season",
}
DOC_LANGS = ("ko", "en", "zh", "vi", "ja")


def _pick(groups: dict[str, Group], codes: list[str]) -> GroupPick:
    gen = next((c for c in codes if c in groups and groups[c].axis == "gen"), None)
    orgs = [c for c in codes if c in groups and groups[c].axis == "org"]
    lang = next((c for c in codes if c in groups and groups[c].axis == "lang"), None)
    return GroupPick(gen=gen, orgs=orgs, lang=lang)


async def me_out(db: AsyncSession, user: User) -> MeOut:
    groups = await group_service.by_code(db)
    by_id = {g.id: g for g in groups.values()}
    pts = await level_service.points_by_group(db, user.id)
    certs = await level_service.certified_groups(db, user.id)
    bounds = await level_service.setting(db, "level_bounds")
    reward = int(await level_service.setting(db, "reward_per_adopt"))

    def _level(gid: int) -> LevelOut:
        p = pts.get(gid, 0)
        lv = level_service.level_for(p, bounds, gid in certs or user.is_team)
        nxt = bounds[lv] if 1 <= lv < len(bounds) else None
        return LevelOut(
            group=by_id[gid].code,
            level=lv,
            points=p,
            certified=by_id[gid].code in (user.certified or {}),
            suspended_until=(user.suspended_until or {}).get(by_id[gid].code),
            next_level_points=nxt,
            adoptions_to_next=max(0, -(-(nxt - p) // reward)) if nxt is not None and reward > 0 else None,
        )

    levels = [_level(gid) for gid in sorted(set(pts) | certs) if gid in by_id]
    saved = (
        await db.execute(select(func.count()).select_from(SavedItem).where(SavedItem.user_id == user.id))
    ).scalar() or 0
    # ADR-011: 찾기에서 저장한 카드(번역 기록 없음, 시드 복사본 아님)도 '저장'에 센다 — 표현(front) 기준
    seed_fronts = select(Card.front).where(Card.user_id.is_(None), Card.device_id.is_(None))
    lookup_saved = (
        await db.execute(
            select(func.count(func.distinct(Card.front))).where(
                Card.user_id == user.id, Card.source_translation_id.is_(None), Card.front.not_in(seed_fronts)
            )
        )
    ).scalar() or 0
    saved = int(saved) + int(lookup_saved)
    adopted = (
        await db.execute(
            select(func.count()).select_from(Answer).where(Answer.answerer_id == user.id, Answer.adopted.is_(True))
        )
    ).scalar() or 0
    days = {
        srs.local_day(t)
        for (t,) in (await db.execute(select(Review.answered_at).where(Review.user_id == user.id))).all()
    }

    prefs = user.doc_prefs or {}
    return MeOut(
        id=user.id,
        email=user.email,
        nickname=user.nickname,
        email_verified=user.email_verified_at is not None,
        my=_pick(groups, user.my_groups or []),
        target=_pick(groups, user.target_groups or []),
        save_original=user.save_original,
        notify=NotifySettings(**{k: v for k, v in (user.notify or {}).items() if k in NOTIFY_KEYS}),
        subscription=user.subscription,
        levels=levels,
        stats=MeStats(
            saved=int(saved), streak=srs.streak(days, srs.local_day(datetime.now(UTC))), adopted=int(adopted)
        ),
        segment="A" if user.segment == "A" else "B" if user.segment == "B" else "",
        doc_lang=str(prefs.get("lang")) if prefs.get("lang") in DOC_LANGS else "ko",
        doc_level="detail" if prefs.get("level") == "detail" else "easy",
    )


async def set_groups(db: AsyncSession, user: User, my: GroupPick, target: GroupPick) -> None:
    groups = await group_service.by_code(db)

    def codes(p: GroupPick, need_gen: bool) -> list[str]:
        cs = [c for c in [p.gen, *p.orgs, p.lang] if c]
        bad = [c for c in cs if c not in groups]
        if bad:
            raise api_error(400, "VALIDATION_ERROR", f"알 수 없는 집단: {', '.join(bad)}", "groups")
        if need_gen and (not p.gen or groups[p.gen].axis != "gen" or not p.orgs):
            raise api_error(400, "VALIDATION_ERROR", "내 집단은 세대 1개와 조직 1개 이상을 골라 주세요", "my")
        return cs

    my_codes = codes(my, True)
    tgt_codes = [c for c in codes(target, False) if c != "lang_ko"]
    if not tgt_codes:  # ADR-011: '이전 조직·세대'는 선택 — 비면 내 집단을 비교 집단으로 둔다
        tgt_codes = list(my_codes)
    user.my_groups, user.target_groups = my_codes, tgt_codes
    user.my_group_id = groups[my.gen].id if my.gen else None
    user.target_group_id = groups[tgt_codes[0]].id
    await db.commit()


async def update_settings(
    db: AsyncSession,
    user: User,
    save_original: bool | None,
    notify: dict | None,
    nickname: str | None,
    segment: str | None = None,
    doc_lang: str | None = None,
    doc_level: str | None = None,
) -> None:
    if save_original is not None:
        user.save_original = save_original
    if segment in ("A", "B"):
        user.segment = segment
    if doc_lang or doc_level:
        prefs = dict(user.doc_prefs or {})
        if doc_lang:
            prefs["lang"] = doc_lang
        if doc_level:
            prefs["level"] = doc_level
        user.doc_prefs = prefs
    if notify:
        bad = set(notify) - NOTIFY_KEYS
        if bad:
            raise api_error(400, "VALIDATION_ERROR", f"알 수 없는 알림 설정: {', '.join(sorted(bad))}", "notify")
        user.notify = {**(user.notify or {}), **notify}
    if nickname:
        user.nickname = nickname.strip()[:40]
    await db.commit()


QUIZ_MAX_PER_DAY = 3


async def _attempts_today(db: AsyncSession, user: User, group: Group) -> int:
    since = datetime.now(UTC) - timedelta(hours=24)
    return int(
        (
            await db.execute(
                select(func.count())
                .select_from(LevelEvent)
                .where(
                    LevelEvent.user_id == user.id,
                    LevelEvent.group_id == group.id,
                    LevelEvent.reason == "quiz_try",
                    LevelEvent.created_at >= since,
                )
            )
        ).scalar()
        or 0
    )


async def _lock_quiz(db: AsyncSession, user: User) -> None:
    """같은 사용자의 퀴즈 발급·채점을 직렬화 — 1회용·하루 3회가 동시 요청에서도 지켜지게 (QA2 재검증 1)."""
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"quiz:{user.id}"})


async def quiz(db: AsyncSession, user: User, group_code: str) -> QuizOut:
    await _lock_quiz(db, user)
    group = (await group_service.by_code(db)).get(group_code)
    if group is None:
        raise api_error(400, "VALIDATION_ERROR", "알 수 없는 집단이에요", "group")
    used = await _attempts_today(db, user, group)
    if used >= QUIZ_MAX_PER_DAY:
        raise api_error(
            429, "RATE_LIMITED", f"인증 퀴즈는 하루 {QUIZ_MAX_PER_DAY}번까지예요", headers={"Retry-After": "86400"}
        )
    size = int(await level_service.setting(db, "quiz_size"))
    rows = (
        await db.execute(
            select(Sense.id, SlangTerm.surface, Sense.meaning)
            .join(SlangTerm, SlangTerm.id == Sense.term_id)
            .where(Sense.group_id == group.id, SlangTerm.status.in_(("seed", "verified")))
        )
    ).all()
    if len(rows) < size:
        raise api_error(400, "VALIDATION_ERROR", "이 집단은 아직 인증 퀴즈를 낼 표현이 부족해요", "group")
    picked = random.sample(rows, size)
    others = [m for _, _, m in rows]
    qs = []
    for sid, surface, meaning in picked:
        wrong = random.sample([m for m in others if m != meaning], 3)
        opts = [meaning, *wrong]
        random.shuffle(opts)
        qs.append(QuizQuestion(id=sid, term=surface, options=opts))
    # 발급한 문항에 묶인 1회용 토큰 (QA2-2: 아무 문항이나 골라 내거나 같은 정답을 반복 제출 못 하게)
    token = create_token(
        user.id, "quiz", user.token_version, {"g": group.code, "ids": [q.id for q in qs], "n": secrets.randbelow(2**31)}
    )
    return QuizOut(
        group=group.code,
        questions=qs,
        pass_mark=int(await level_service.setting(db, "quiz_pass")),
        quiz_token=token,
        attempts_left=QUIZ_MAX_PER_DAY - used,
    )


async def grade_quiz(
    db: AsyncSession, user: User, group_code: str, quiz_token: str, answers: list[tuple[int, str]]
) -> QuizResult:
    group = (await group_service.by_code(db)).get(group_code)
    if group is None:
        raise api_error(400, "VALIDATION_ERROR", "알 수 없는 집단이에요", "group")
    try:
        data = decode_token(quiz_token, "quiz")
    except TokenError as e:
        raise api_error(400, "INVALID_TOKEN", "퀴즈를 다시 받아 주세요", str(e)) from e
    if int(data["sub"]) != user.id or data.get("g") != group.code:
        raise api_error(400, "INVALID_TOKEN", "이 퀴즈의 응시자가 아니에요")
    ids = [int(i) for i in data.get("ids", [])]
    given = [sid for sid, _ in answers]
    if sorted(given) != sorted(ids) or len(set(given)) != len(given):
        raise api_error(400, "VALIDATION_ERROR", f"받은 {len(ids)}문항에 한 번씩 답해 주세요", "answers")
    nonce = int(data.get("n", 0))
    await _lock_quiz(db, user)
    dup = (
        await db.execute(
            select(func.count())
            .select_from(LevelEvent)
            .where(LevelEvent.user_id == user.id, LevelEvent.reason == "quiz_try", LevelEvent.ref_id == nonce)
        )
    ).scalar()
    if dup:
        raise api_error(409, "ALREADY_SUBMITTED", "이미 채점한 퀴즈예요. 새로 받아 주세요")
    if await _attempts_today(db, user, group) >= QUIZ_MAX_PER_DAY:
        raise api_error(
            429, "RATE_LIMITED", f"인증 퀴즈는 하루 {QUIZ_MAX_PER_DAY}번까지예요", headers={"Retry-After": "86400"}
        )
    await level_service.add_event(db, user.id, group.id, 0, "quiz_try", nonce)  # 응시 기록 (1회용·하루 한도)
    meanings = dict(
        (await db.execute(select(Sense.id, Sense.meaning).where(Sense.id.in_(ids), Sense.group_id == group.id))).all()
    )
    correct = sum(1 for sid, choice in answers if meanings.get(sid) == choice)
    passed = correct >= int(await level_service.setting(db, "quiz_pass"))
    if passed and group.id not in await level_service.certified_groups(db, user.id):
        await level_service.add_event(db, user.id, group.id, 0, "certified", None)
    await db.commit()
    lv = await level_service.level_of(db, user, group)
    return QuizResult(passed=passed, correct=correct, total=len(ids), level=lv)


async def stale_level_events(db: AsyncSession) -> int:  # pragma: no cover - 운영 점검용
    return (await db.execute(select(func.count()).select_from(LevelEvent))).scalar() or 0
