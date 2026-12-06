"""단어 조회 (ADR-011 핵심 플로우 ①②③): 모르는 말 → 우리 조직에서의 뜻 + 다른 데서는 → 카드 저장.

문장 번역 LLM 호출이 없다. 사전 히트는 수십 ms. 사전에 없으면 ADR-010 경로
(말뭉치 사용례 → 지식DB → Claude 조사 1회·캐시)로 뜻을 찾고, 즉시 학습이 다음 조회를 사전 히트로 만든다.
조회어는 저장하지 않는다(피드백 후보에 표현 조각만, ADR-010 규칙과 동일).
"""

from __future__ import annotations

import json
import logging
import random
from typing import Any

from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM
from app.models import Card, Group, User
from app.schemas import LookupOut, LookupSaveIn, LookupSaveOut, LookupSenseOut
from app.services import (
    evidence_service,
    group_service,
    knowledge_service,
    learn_service,
    lexicon_service,
    safety_service,
    sense_service,
)
from app.services.card_service import _distractors
from app.services.sense_service import SenseCand
from app.services.textnorm import core, normalize, nospace
from app.settings import get_settings

log = logging.getLogger("alss.lookup")
MAX_QUERY = 40
NO_MINE_HINT = "우리 조직 사전엔 아직 없는 말이에요 — 다른 데서는 이렇게 써요"
UNKNOWN_HINT = "사전·말뭉치·AI 조사 어디에도 확인되는 뜻이 없어요. 오타이거나 아주 새로운 표현일 수 있어요"
AXIS_ORDER = {"org": 0, "gen": 1, "lang": 2}
# 탐지가 질의를 못 덮을 때(예 '스파이크' → 사전엔 '스파이크 치다'):
# 공백 뺀 표제어·변이형이 질의로 시작하는 표현 → 포함하는 표현.
# 시드·검증 표현을 후보보다, 짧은 표제어를 먼저. 1글자 질의는 정확히 같은 표제어만(잡음 방지).
PREFIX_SQL = sql(
    """
    SELECT t.id, t.surface
    FROM slang_terms t
    WHERE t.status <> 'deprecated' AND t.lang = ANY(CAST(:langs AS text[]))
      AND EXISTS (SELECT 1 FROM senses s WHERE s.term_id = t.id AND s.audit <> 'implausible')
      AND (replace(t.surface, ' ', '') ILIKE :contains
           OR EXISTS (SELECT 1 FROM unnest(t.variants) v WHERE replace(v, ' ', '') ILIKE :contains))
    ORDER BY (t.status IN ('seed', 'verified')) DESC,
             (replace(t.surface, ' ', '') ILIKE :prefix
              OR EXISTS (SELECT 1 FROM unnest(t.variants) v WHERE replace(v, ' ', '') ILIKE :prefix)) DESC,
             length(t.surface), t.id
    LIMIT 1
    """
)


def _sense_out(c: SenseCand, groups: dict[str, Group]) -> LookupSenseOut:
    g = groups.get(c.group)
    return LookupSenseOut(
        group=c.group,
        label=g.label if g else c.group,
        axis=g.axis if g else "",
        meaning=c.meaning,
        nuance=c.nuance,
        register=c.register,
        polarity=c.polarity,
        verified=c.verified,
        examples=list(c.examples[:2]),
    )


def _pick_span(index: Any, q: str, langs: set[str]) -> Any:
    """질의 전체(또는 대부분)를 덮는 span 하나. 단어 조회라 문장 속 부분 히트는 쓰지 않는다."""
    spans = index.spot(q, langs=langs)
    c = core(q)
    if not spans or not c:
        return None
    best = max(spans, key=lambda sp: len(nospace(sp.text)))
    covered = len(nospace(core(best.text)))
    return best if covered >= 0.6 * len(c) else None


async def _prefix_term(db: AsyncSession, q: str, langs: set[str]) -> tuple[int, str] | None:
    key = nospace(core(q))
    if not key:
        return None
    # 1글자('킵')는 정확히 같은 표제어·변이형만, 2글자는 앞부분 일치, 3글자부터 포함 일치
    contains = key if len(key) < 2 else f"%{key}%" if len(key) >= 3 else f"{key}%"
    row = (await db.execute(PREFIX_SQL, {"langs": sorted(langs), "contains": contains, "prefix": f"{key}%"})).first()
    return (int(row[0]), str(row[1])) if row else None


def _apply_safe(out: LookupOut, safe: bool) -> LookupOut:
    """수위 높은 예문·표현 가리기(토글). 뜻은 그대로 두고 가린 수만 알려 준다."""
    out.safe = safe
    out.explicit = safety_service.is_explicit(out.term or out.query)
    if not safe:
        return out
    hidden = 0
    out.examples, n = safety_service.filter_texts(out.examples, safe=True)
    hidden += n
    out.team_phrases, n = safety_service.filter_texts(out.team_phrases, safe=True)
    hidden += n
    for sense in [out.mine, *out.others]:
        if sense is None:
            continue
        sense.examples, n = safety_service.filter_texts(sense.examples, safe=True)
        hidden += n
    out.hidden = hidden
    return out


async def lookup(
    db: AsyncSession, q_raw: str, my: list[str], bg: list[str], *, llm: LLM, safe: bool = True
) -> LookupOut:
    s = get_settings()
    groups = await group_service.by_code(db)
    q, _ = normalize(q_raw)
    q = q.strip()[:MAX_QUERY]
    if not core(q):
        raise ValueError("찾을 말을 입력해 주세요")
    my = [c for c in my if c in groups]
    bg = [c for c in bg if c in groups and c not in my]
    index = await lexicon_service.get_index(db)
    langs = lexicon_service.spot_langs(groups, my + bg)
    span = _pick_span(index, q, langs)
    out = LookupOut(query=q)
    hit: tuple[int, str] | None = (span.term_id, span.surface) if span is not None else None
    approx = False
    if hit is None:
        try:
            async with db.begin_nested():
                hit = await _prefix_term(db, q, langs)
            approx = hit is not None
        except Exception as e:  # noqa: BLE001
            log.warning(json.dumps({"event": "lookup_prefix", "ok": False, "reason": type(e).__name__}))

    cands: list[SenseCand] = []
    if hit is not None:
        cands = (await sense_service.load(db, [hit[0]])).get(hit[0], [])
        if not cands:  # 뜻이 전부 감사(audit)에서 걸러진 표현은 사전에 없는 것으로 본다 (10주차 HAL-003)
            hit = None
    if hit is not None:  # ---- 사전 경로 ----
        term_id, surface = hit
        out.term = surface
        mine = next((c for g in my for c in cands if c.group == g), None)  # my 순서(조직 먼저)대로 — 후보 순서가 아니라
        others = [c for c in cands if c is not mine]
        # ADR-012: 공통 회사말은 여러 조직에 같은 뜻 — 같은 뜻은 '다른 데서는'에서 빼고 한 줄로 알려 준다
        same = [c for c in others if mine is not None and nospace(c.meaning) == nospace(mine.meaning)]
        others = [c for c in others if c not in same]
        rank = {code: i for i, code in enumerate(bg)}
        others.sort(key=lambda c: (rank.get(c.group, 99), AXIS_ORDER.get(groups[c.group].axis, 9)))
        out.mine = _sense_out(mine, groups) if mine else None
        out.others = [_sense_out(c, groups) for c in others[:6]]
        team: list[str] = []
        for c in cands:
            for g in my:
                for p in c.phrases(g):
                    if p not in team and nospace(p) != nospace(surface):
                        team.append(p)
        out.team_phrases = team[:5]
        primary = mine or (others[0] if others else None)
        out.meaning = primary.meaning if primary else ""
        out.examples = list((primary.examples if primary else [])[:3])
        out.basis = "사전"
        if mine is not None:
            out.confidence = 0.95 if mine.verified else 0.6
            out.hint = "" if mine.verified else "사전 후보(아직 검증 전) 뜻이에요"
        else:
            out.confidence = 0.5
            out.hint = NO_MINE_HINT
        if same:
            labels = "·".join(group_service.short_label(groups[c.group].label) for c in same[:4])
            out.hint = (out.hint + " " if out.hint else "") + f"{labels}에서도 같은 뜻이에요"
        if approx and nospace(surface) != nospace(q):
            out.hint = f"'{q}'(으)로 찾은 사전 표현 '{surface}'예요. " + out.hint
        return _apply_safe(out, safe)

    # ---- 사전에 없음: 말뭉치 사용례 → 지식DB → Claude 조사 (ADR-010) ----
    oov = evidence_service.oov_candidates(q, [], max_n=1) or [
        evidence_service.OovToken(q, 0, len(q), -99.0, "short_input")
    ]
    axis_of = {c: g.axis for c, g in groups.items()}
    evidences: list[evidence_service.Evidence] = []
    try:
        async with db.begin_nested():
            evidences = await evidence_service.retrieve(db, oov[:1], axis_of)
    except Exception as e:  # noqa: BLE001
        log.warning(json.dumps({"event": "lookup_evidence", "ok": False, "reason": type(e).__name__}))
    ev = evidences[0] if evidences else evidence_service.Evidence(q, 0, len(q))
    out.evidence_count = ev.count
    out.examples = list(ev.sents[:3])

    k: knowledge_service.Knowledge | None = None
    try:
        async with db.begin_nested():
            found = await knowledge_service.lookup(db, [ev.token])
        k = found.get(ev.token)
    except Exception as e:  # noqa: BLE001
        log.warning(json.dumps({"event": "lookup_knowledge", "ok": False, "reason": type(e).__name__}))
    if k is None and s.RESEARCH_ENABLED and llm.enabled:
        src_label = group_service.profile(groups, my)[0] if my else ""
        context = " / ".join(ev.sents[:3]) if ev.sents else "(사용례 없음)"
        k = await knowledge_service.research(llm, ev.token, context=context, src_label=src_label)
        if k is not None:
            try:
                async with db.begin_nested():
                    await knowledge_service.store(db, k)
                await db.commit()
            except Exception as e:  # noqa: BLE001
                log.info(json.dumps({"event": "knowledge_store", "ok": False, "reason": type(e).__name__}))
    if k is not None and k.known:
        out.meaning, out.basis = k.meaning, "지식DB"
        conf = min(s.RESEARCH_CONF_MAX, k.confidence) if k.confidence >= 0.6 else s.RESEARCH_CONF_MAX - 0.15
        out.confidence = round(conf, 2)
        out.sources = [{"title": x.get("title", ""), "url": x.get("url", "")} for x in k.sources[:5]]
        n_src = len(k.sources)
        out.hint = f"AI가 최신 정보로 조사한 뜻이에요(출처 {n_src}개)" if n_src else "AI가 조사한 뜻이에요(출처 미확인)"
        if k.nuance:
            out.others = [LookupSenseOut(group="", label="어감", axis="", meaning=k.nuance)]
        if k.examples and not out.examples:
            out.examples = list(k.examples[:3])
    else:
        out.basis = "모름"
        out.confidence = s.UNKNOWN_CONF_MAX
        out.hint = (
            f"말뭉치에 {ev.count}건 보이지만 뜻이 확정되지 않은 표현이에요 — 사용례를 참고하세요"
            if ev.count >= s.EVIDENCE_MIN_FOR_ESTIMATE
            else UNKNOWN_HINT
        )
    # 피드백·즉시 학습: 다음 사람은 사전 히트로 받게 (원문이 아니라 표현 조각만)
    try:
        async with db.begin_nested():
            await evidence_service.feedback(db, [ev])
            if s.LEARN_ENABLED and llm.enabled:
                if k is not None and k.known and k.confidence >= s.LEARN_KNOWLEDGE_MIN_CONF:
                    await learn_service.schedule(db, [ev.token], None, from_knowledge=True)
                elif ev.count >= s.LEARN_MIN_COUNT:
                    await learn_service.schedule(db, [ev.token], None)
        await db.commit()
    except Exception as e:  # noqa: BLE001
        log.info(json.dumps({"event": "lookup_feedback", "ok": False, "reason": type(e).__name__}))
    return _apply_safe(out, safe)


async def _grounded(db: AsyncSession, term: str, meaning: str, my_code: str, groups: dict[str, Group]) -> bool:
    """저장 요청이 사전(표제어·변이형 + 그 표현의 뜻 중 하나) 또는 지식DB(조사한 뜻)에 근거하는지.
    화면은 조회 응답 값을 그대로 보내므로 통과하고, API를 직접 쳐서 지어낸 표현·뜻은 거절한다 (10주차 보고서 D-01)."""
    want = nospace(meaning)
    if len(want) < 2:
        return False
    langs = lexicon_service.spot_langs(groups, [my_code])
    span = _pick_span(await lexicon_service.get_index(db), term, langs)
    term_id: int | None = int(span.term_id) if span is not None else None
    if term_id is None:
        row = await _prefix_term(db, term, langs)
        term_id = row[0] if row else None
    if term_id is not None:
        cands = (await sense_service.load(db, [term_id])).get(term_id, [])
        if any(want in nospace(c.meaning) for c in cands):  # 화면은 뜻을 그대로 보내고, 테스트는 앞부분만 쓰기도 한다
            return True
    k = (await knowledge_service.lookup(db, [term])).get(term)
    return k is not None and k.known and want in nospace(k.meaning)


async def save(db: AsyncSession, user: User, body: LookupSaveIn) -> LookupSaveOut:
    """조회 결과 → 내 학습 카드: 단어 카드("우리 조직에서 이 말의 뜻은?") + 등가 표현이 있으면 "우리 조직 말로는?"."""
    groups = await group_service.by_code(db)
    my = groups.get(body.my_group)
    if my is None:
        raise ValueError("알 수 없는 집단")
    if not await _grounded(db, body.term, body.meaning, my.code, groups):
        raise ValueError("사전이나 AI 조사에서 확인된 뜻만 카드로 저장할 수 있어요")
    origin = groups.get(body.origin_group or "")
    my_label = group_service.short_label(my.label)
    existing = {
        (c.front, c.question)
        for c in (await db.execute(select(Card).where(Card.user_id == user.id, Card.front == body.term))).scalars()
    }
    distract = await _distractors(db, my.code, 1, [body.meaning] + body.team_phrases)
    cards: list[Card] = []

    q1 = f"{my_label}에서 이 말의 뜻은?"
    if (body.term, q1) not in existing:
        wrong = (
            body.other_meaning
            or next((d["meaning"] for d in distract if d["meaning"] != body.meaning), None)
            or "잘 모르겠다는 말"
        )
        cards.append(
            Card(
                user_id=user.id,
                kind="word",
                front=body.term,
                meaning=body.meaning[:200],
                question=q1,
                options=_shuffle(
                    [{"text": body.meaning[:120], "correct": True}, {"text": wrong[:120], "correct": False}]
                ),
                explanation=f"'{wrong}'는 다른 뜻이에요" if body.other_meaning else "",
                src_group_id=origin.id if origin else None,
                tgt_group_id=my.id,
            )
        )
    q2 = f"{my_label} 말로는?"
    if body.team_phrases and (body.term, q2) not in existing:
        right = body.team_phrases[0]
        wrong_p = next((d["phrase"] for d in distract if d["phrase"] != right), None) or "잘 모르겠네"
        cards.append(
            Card(
                user_id=user.id,
                kind="word",
                front=body.term,
                meaning=body.meaning[:200],
                question=q2,
                options=_shuffle([{"text": right[:120], "correct": True}, {"text": wrong_p[:120], "correct": False}]),
                explanation="",
                src_group_id=origin.id if origin else None,
                tgt_group_id=my.id,
            )
        )
    for c in cards:
        db.add(c)
    await db.flush()
    ids = [c.id for c in cards]
    await db.commit()
    return LookupSaveOut(cards=len(cards), card_ids=ids, already=not cards)


def _shuffle(opts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    random.shuffle(opts)
    return opts
