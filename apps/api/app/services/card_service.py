"""학습 카드 (명세 6.4, CR-7·8): 저장 → 단어 카드 1 + 문장 카드 1을 요청 안에서 바로 생성.

원문은 원문 저장을 켜도 카드에 복사하지 않는다 ('원문은 translations.input_text에만').
문장 카드 앞면은 상대 집단의 말(phrase), 질문은 '이 말의 뜻은?'.
피드백 루프(8.4): 사전에 없던 핵심 표현은 slang_terms에 ai_candidate로 등록한다.
"""

import json
import logging
import random
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import any_, func, select, update
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, LLMError
from app.ai.prompts import render
from app.models import Card, Equivalent, Group, Job, Review, SavedItem, Sense, SlangTerm, Translation, User
from app.schemas import CardContext, CardOption, CardOut, ReviewOut, SaveOut, TodayOut
from app.services import budget, group_service, jobs, quiz_service, srs
from app.services.textnorm import core, nospace
from app.settings import get_settings

log = logging.getLogger("alss.cards")


class NotFound(Exception):
    pass


def _primary(codes: list[str], groups: dict[str, Group]) -> Group | None:
    """카드 라벨용 대표 집단: 세대 > 조직 > 언어 순."""
    for axis in ("gen", "org", "lang"):
        for c in codes:
            g = groups.get(c)
            if g and g.axis == axis:
                return g
    return None


def _label(card: Card, groups_by_id: dict[int, Group]) -> str:
    base = "단어 카드" if card.kind == "word" else "문장 카드"
    quiz = str((card.extra or {}).get("quiz") or "") if isinstance(card.extra, dict) else ""
    base = quiz_service.QUIZ_LABEL.get(quiz, base)  # ADR-012: 상황 카드·빈칸 카드·눈치 카드…
    s = groups_by_id.get(card.src_group_id or -1)
    t = groups_by_id.get(card.tgt_group_id or -1)
    if s and t and s.id != t.id:
        return f"{base} · {group_service.short_label(s.label)} 말 → {group_service.short_label(t.label)} 말"
    if t:  # ADR-011: 조직 사전에서 만든 카드 — '단어 카드 · 개발팀 말'
        return f"{base} · {group_service.short_label(t.label)} 말"
    return base


def to_out(card: Card, groups_by_id: dict[int, Group]) -> CardOut:
    opts = [CardOption(text=str(o.get("text", "")), correct=bool(o.get("correct"))) for o in card.options or []]
    ex: dict[str, Any] = card.extra if isinstance(card.extra, dict) else {}
    other_raw = ex.get("other")
    other: dict[str, Any] = other_raw if isinstance(other_raw, dict) else {}
    return CardOut(
        id=card.id,
        kind="sentence" if card.kind == "sentence" else "word",
        label=_label(card, groups_by_id),
        front=card.front,
        meaning=card.meaning,
        question=card.question,
        options=opts,
        explanation=card.explanation,
        seed=card.source_translation_id is None,  # 시드 카드(또는 사용자에게 복사된 시드)
        quiz=str(ex.get("quiz") or ""),
        term_id=int(ex["term_id"]) if ex.get("term_id") is not None else None,
        context=CardContext(
            example=str(ex.get("example") or ""),
            situation=str(ex.get("situation") or ""),
            nuance=str(ex.get("nuance") or ""),
            other_label=str(other.get("label") or ""),
            other_meaning=str(other.get("meaning") or ""),
            topic=str(ex.get("topic") or ""),
        )
        if ex
        else None,
    )


DISTRACTOR_SQL = sql(
    """
    SELECT e.phrase, s.meaning, s.polarity
    FROM equivalents e
    JOIN senses s ON s.id = e.sense_id
    JOIN groups g ON g.id = e.target_group_id
    WHERE g.code = :tgt AND e.phrase <> ALL(CAST(:exclude AS text[]))
    ORDER BY (s.polarity <> :pol) DESC, random()
    LIMIT 6
    """
)


async def _distractors(db: AsyncSession, tgt: str, polarity: int, exclude: list[str]) -> list[dict[str, Any]]:
    rows = (await db.execute(DISTRACTOR_SQL, {"tgt": tgt, "pol": polarity, "exclude": exclude or [""]})).mappings()
    return [dict(r) for r in rows]


def _has_original(value: str, original: str) -> bool:
    o = core(original)
    return len(o) >= 6 and o in core(value)


def _valid_card(c: Any) -> bool:
    if not isinstance(c, dict) or c.get("kind") not in ("word", "sentence"):
        return False
    opts = c.get("options")
    if not isinstance(opts, list) or len(opts) != 2:
        return False
    if sum(1 for o in opts if isinstance(o, dict) and o.get("correct") is True) != 1:
        return False
    return all(isinstance(o, dict) and str(o.get("text", "")).strip() for o in opts) and bool(
        str(c.get("front", "")).strip()
    )


def _template_cards(out: dict[str, Any], tgt_label: str, distractors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """LLM이 없거나 실패했을 때: 사전·번역 결과만으로 만드는 카드."""
    cards: list[dict[str, Any]] = []
    phrase = out.get("phrase") or ""
    meaning = out.get("meaning") or ""
    keys = out.get("key_terms") or [s.get("term") for s in out.get("sources") or []]
    d_phrase = next((d for d in distractors if d["phrase"] != phrase), None)
    if keys and phrase:
        right = phrase.split(",")[0].strip()
        wrong = d_phrase["phrase"] if d_phrase else "잘 모르겠네"
        opts = [{"text": right, "correct": True}, {"text": wrong, "correct": False}]
        random.shuffle(opts)
        cards.append(
            {
                "kind": "word",
                "front": keys[0],
                "meaning": meaning.split("·")[0].strip(),
                "question": f"{tgt_label} 말로는?",
                "options": opts,
                "explanation": f"'{wrong}'는 {d_phrase['meaning']}" if d_phrase else "",
            }
        )
    d_mean = next((d for d in distractors if d["meaning"] and d["meaning"] != meaning), None)
    if phrase and meaning:
        wrong_m = d_mean["meaning"] if d_mean else "잘 모르겠다는 말"
        opts = [{"text": meaning, "correct": True}, {"text": wrong_m, "correct": False}]
        random.shuffle(opts)
        cards.append(
            {
                "kind": "sentence",
                "front": phrase,
                "meaning": meaning,
                "question": "이 말의 뜻은?",
                "options": opts,
                "explanation": f"'{wrong_m}'는 다른 뜻이에요" if d_mean else "",
            }
        )
    return cards


async def _build_cards(db: AsyncSession, tr: Translation, llm: LLM) -> list[Card]:
    """번역 결과로 단어 카드 1 + 문장 카드 1 (저장 전 객체). LLM이 없거나 실패하면 사전·템플릿."""
    s = get_settings()
    groups = await group_service.by_code(db)
    out = dict(tr.output or {})
    src = _primary(tr.src_groups, groups)
    tgt = _primary([g for g in tr.tgt_groups if groups.get(g) and groups[g].axis != "lang"] or tr.tgt_groups, groups)
    tgt_label = group_service.short_label(tgt.label) if tgt else "상대 집단"
    polarity = -1 if out.get("mood") in ("거절", "불만") else 1
    distractors = await _distractors(db, tgt.code if tgt else "", polarity, [out.get("phrase") or ""])

    card_dicts: list[dict[str, Any]] = []
    usage: dict[str, int] = {}
    if llm.enabled and out.get("phrase") and not await budget.exceeded(db):  # 예산 초과면 템플릿 카드
        # 원문(input_text)은 넘기지 않는다: 카드에 원문이 복사되면 안 됨 ('원문은 input_text에만')
        tj = {k: out.get(k) for k in ("phrase", "meaning", "mood", "register", "key_terms", "used_terms")}
        try:
            raw = await llm.complete_json(
                render(
                    "cards",
                    translation_json=json.dumps(tj, ensure_ascii=False),
                    distractors=json.dumps(
                        [{"phrase": d["phrase"], "meaning": d["meaning"]} for d in distractors], ensure_ascii=False
                    ),
                    tgt_label=tgt_label,
                    sentence_front_rule="번역 결과 phrase",
                    sentence_question="이 말의 뜻은?",
                ),
                name="cards",
                timeout=s.CARDS_TIMEOUT_S,
                temperature=s.LLM_TEMPERATURE_CARDS,
                max_tokens=s.LLM_MAX_TOKENS_CARDS,
                usage=usage,
            )
            card_dicts = [c for c in (raw.get("cards") or []) if _valid_card(c)][:2]
            if tr.input_text and any(_has_original(str(c.get("front", "")), tr.input_text) for c in card_dicts):
                card_dicts = []
        except LLMError:
            card_dicts = []
    await budget.record(db, usage.get("in", 0), usage.get("out", 0))
    if not card_dicts:
        card_dicts = _template_cards(out, tgt_label, distractors)
    return [
        Card(
            kind=c["kind"],
            front=str(c["front"]).strip()[:200],
            meaning=str(c.get("meaning") or "").strip()[:200],
            question=str(c.get("question") or "").strip()[:100],
            options=[{"text": str(o["text"]).strip()[:120], "correct": bool(o["correct"])} for o in c["options"]],
            explanation=str(c.get("explanation") or "").strip()[:200],
            source_translation_id=tr.id,
            src_group_id=src.id if src else None,
            tgt_group_id=tgt.id if tgt else None,
        )
        for c in card_dicts
    ]


async def _register_candidates(
    db: AsyncSession, tr: Translation, out: dict[str, Any], groups: dict[str, Group]
) -> None:
    """used_terms에 없는 핵심 표현을 ai_candidate로 (8.4). 이미 사전에 있으면 건너뛴다."""
    used = {nospace(t) for t in out.get("used_terms") or []} | {
        nospace(x.get("term", "")) for x in out.get("sources") or []
    }
    src = _primary(tr.src_groups, groups)
    kor_tgts = [groups[g] for g in tr.tgt_groups if g in groups and groups[g].axis != "lang"]
    if src is None:
        return
    for key in out.get("key_terms") or []:
        k = " ".join(str(key).split())[:60]
        if len(nospace(k)) < 2 or nospace(k) in used:
            continue
        exists = (
            await db.execute(
                select(func.count())
                .select_from(SlangTerm)
                .where((func.replace(SlangTerm.surface, " ", "") == nospace(k)) | (k == any_(SlangTerm.variants)))
            )
        ).scalar()
        if exists:
            # 이미 후보로 있는 표현을 또 저장 → 그 집단 sense의 evidence_count +1 (7.6-1, 5명 이상이면 검증 큐 위로)
            await db.execute(
                update(Sense)
                .where(
                    Sense.group_id == src.id,
                    Sense.term_id.in_(
                        select(SlangTerm.id).where(
                            func.replace(SlangTerm.surface, " ", "") == nospace(k), SlangTerm.status == "ai_candidate"
                        )
                    ),
                )
                .values(evidence_count=Sense.evidence_count + 1)
            )
            continue
        term = SlangTerm(
            surface=k, variants=[], status="ai_candidate", source="user_saved", source_translation_id=tr.id
        )
        sense = Sense(
            group_id=src.id,
            meaning=(out.get("meaning") or "")[:200],
            register=out.get("register") or "중립",
            polarity=-1 if out.get("mood") in ("거절", "불만") else (1 if out.get("mood") in ("감탄", "칭찬") else 0),
            confidence=0.3,
            evidence_count=1,
        )
        term.senses.append(sense)
        if out.get("phrase") and kor_tgts:
            sense.equivalents.append(Equivalent(target_group_id=kor_tgts[0].id, phrase=str(out["phrase"])[:200]))
        db.add(term)


# ---------- 본 개발: 저장 → saved_items → 워커가 카드 생성, 오늘의 카드, 복습(SM-2) ----------


async def save_for_user(db: AsyncSession, translation_id: int, user: User) -> SaveOut:
    """POST /translate/{id}/save → saved_items + make_cards 작업 (CR-7)."""
    # 동시에 두 번 저장해도 saved_items·카드가 한 벌이 되게 행 잠금
    tr = (
        await db.execute(select(Translation).where(Translation.id == translation_id).with_for_update())
    ).scalar_one_or_none()
    if tr is None or tr.user_id != user.id:
        raise NotFound("번역을 찾을 수 없어요")
    item = (
        await db.execute(select(SavedItem).where(SavedItem.user_id == user.id, SavedItem.translation_id == tr.id))
    ).scalar_one_or_none()
    if item is None:
        item = SavedItem(user_id=user.id, translation_id=tr.id)
        db.add(item)
        await db.flush()
    else:
        # 이미 저장한 번역: 진행 중이거나 끝난 작업이 있으면 그것을 돌려준다 (작업·카드 중복 방지)
        prev = (
            (
                await db.execute(
                    select(Job)
                    .where(
                        Job.kind == "make_cards",
                        Job.user_id == user.id,
                        Job.payload["translation_id"].as_integer() == tr.id,
                        Job.status.in_(("queued", "running", "done")),
                    )
                    .order_by(Job.id.desc())
                )
            )
            .scalars()
            .first()
        )
        if prev is not None:
            await db.commit()
            return SaveOut(saved_item_id=item.id, job_id=prev.id, new_job=False)
    job = await jobs.enqueue(db, "make_cards", {"translation_id": tr.id, "user_id": user.id}, user.id)
    await db.commit()
    return SaveOut(saved_item_id=item.id, job_id=job.id)


@jobs.register("make_cards", retries=1, backoff_s=2.0)
async def _make_cards_job(db: AsyncSession, job: Job) -> dict[str, Any]:
    from app.ai.llm import get_llm

    # 같은 번역의 작업이 겹쳐도 카드는 한 벌: 번역 행을 잠그고 확인
    tr = (
        await db.execute(
            select(Translation).where(Translation.id == int(job.payload["translation_id"])).with_for_update()
        )
    ).scalar_one_or_none()
    user = await db.get(User, int(job.payload["user_id"]))
    if tr is None or user is None:
        return {"cards": []}
    existing = list(
        (await db.execute(select(Card).where(Card.source_translation_id == tr.id, Card.user_id == user.id))).scalars()
    )
    if existing:  # 같은 번역을 두 번 저장해도 카드는 한 벌
        return {"cards": [c.id for c in existing]}
    cards = await _build_cards(db, tr, get_llm())
    for c in cards:
        c.user_id = user.id
        db.add(c)
    groups = await group_service.by_code(db)
    await _register_candidates(db, tr, dict(tr.output or {}), groups)
    await db.flush()
    return {"cards": [c.id for c in cards]}


async def _org_starter_cards(db: AsyncSession, user: User, need: int) -> int:
    """ADR-011: 카드가 모자라면 세대 번역 시드보다 먼저 **우리 조직 사전**에서 '{조직}에서 이 말의 뜻은?' 카드를 만든다.

    ADR-012: 카드는 quiz_service(뜻 고르기, 보기 3 + 정답 뒤 맥락)로. 주제가 있는 표현(코스 1일차부터) 우선.
    수위 높은 표현은 넣지 않는다. 만든 장수를 돌려준다.
    """
    groups = await group_service.by_code(db)
    codes = [c for c in (user.my_groups or []) if c in groups and groups[c].axis == "org"]
    if need <= 0 or not codes:
        return 0
    have = {f for (f,) in (await db.execute(select(Card.front).where(Card.user_id == user.id))).all()}
    pool = await quiz_service.load_pool(db, codes)
    seen: set[int] = set()
    rows = []
    for r in pool:
        if r.term_id in seen or r.surface in have:
            continue
        seen.add(r.term_id)
        rows.append(r)
    random.shuffle(rows)
    rows.sort(key=lambda r: (not r.topic, not r.examples))  # 코스에 들어간 표현(예문 있는 것) 먼저
    made = 0
    # 자동 추천 카드는 조금 뒤 순서 — 사용자가 방금 저장한 카드가 먼저 나오게 (오늘 창 1시간 안)
    due = datetime.now(UTC) + timedelta(minutes=10)
    for r in rows:
        if made >= need:
            break
        card = quiz_service.build(r, "meaning", pool, user_id=user.id, due_at=due)
        if card is None:
            continue
        db.add(card)
        made += 1
    await db.flush()
    return made


async def _clone_seed_cards(db: AsyncSession, user: User, need: int) -> None:
    """저장 카드가 5장 미만이면 시드 카드 세트에서 채운다 (이슈 1). 사용자별 간격 반복 상태를 위해 복사."""
    have = {f for (f,) in (await db.execute(select(Card.front).where(Card.user_id == user.id))).all()}
    seeds = (
        await db.execute(select(Card).where(Card.user_id.is_(None), Card.device_id.is_(None)).order_by(Card.id))
    ).scalars()
    for s in seeds:
        if need <= 0:
            break
        if s.front in have:
            continue
        db.add(
            Card(
                user_id=user.id,
                kind=s.kind,
                front=s.front,
                meaning=s.meaning,
                question=s.question,
                options=s.options,
                explanation=s.explanation,
                src_group_id=s.src_group_id,
                tgt_group_id=s.tgt_group_id,
            )
        )
        need -= 1
    await db.flush()


async def _progress(db: AsyncSession, user: User) -> tuple[int, int]:
    """(오늘 맞힌 카드 수 ≤5, 연속 학습일)."""
    now = datetime.now(UTC)
    since = now - timedelta(days=400)
    rows = (
        await db.execute(
            select(Review.card_id, Review.answered_correct, Review.answered_at).where(
                Review.user_id == user.id, Review.answered_at >= since
            )
        )
    ).all()
    today = srs.local_day(now)
    done = len({cid for cid, ok, at in rows if ok and srs.local_day(at) == today})
    days = {srs.local_day(at) for _, _, at in rows}
    return min(get_settings().CARDS_PER_DAY, done), srs.streak(days, today)


async def today(db: AsyncSession, user: User) -> TodayOut:
    n = get_settings().CARDS_PER_DAY
    total = (await db.execute(select(func.count()).select_from(Card).where(Card.user_id == user.id))).scalar() or 0
    if total < n:
        need = n - int(total)
        need -= await _org_starter_cards(db, user, need)  # 우리 조직 말 먼저 (ADR-011)
        if need > 0:
            await _clone_seed_cards(db, user, need)
        await db.commit()
    due = list(
        (
            await db.execute(
                select(Card)
                .where(Card.user_id == user.id, Card.due_at <= datetime.now(UTC) + timedelta(hours=1))
                .order_by(Card.due_at, Card.id)
                .limit(n)
            )
        ).scalars()
    )
    groups_by_id = {g.id: g for g in await group_service.list_groups(db)}
    done, streak = await _progress(db, user)
    return TodayOut(cards=[to_out(c, groups_by_id) for c in due], done=done, streak=streak, goal=n)


async def review(db: AsyncSession, user: User, card_id: int, correct: bool) -> ReviewOut:
    card = await db.get(Card, card_id)
    if card is None or card.user_id != user.id:
        raise NotFound("카드를 찾을 수 없어요")
    now = datetime.now(UTC)
    nxt = srs.next_schedule(card.interval_days, card.ease, card.lapses, correct, now)
    card.interval_days, card.ease, card.lapses, card.due_at = nxt.interval_days, nxt.ease, nxt.lapses, nxt.due_at
    if correct:
        card.correct_count += 1
    else:
        card.wrong_count += 1
    db.add(Review(card_id=card.id, user_id=user.id, answered_correct=correct, answered_at=now))
    await db.commit()
    done, streak = await _progress(db, user)
    return ReviewOut(next_due=nxt.due_at, score_delta=10 if correct else 0, done=done, streak=streak)
