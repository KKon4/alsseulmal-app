"""맥락 해설 (명세 6.2, CR-6): 같은 문장이 집단마다 어떻게 다르게 들리는지 비교 + 추천 대응.

비교 집단 2개 = 지금 조직(상대 집단의 조직) / 이전 직장(내 조직). 조직이 없으면 세대로 채운다.
사전에 sense가 있는 집단은 그 뜻 그대로('사전'), 없는 집단은 LLM 추정('추정').
"""

import json
import logging
from collections import OrderedDict
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM, LLMError
from app.ai.prompts import render
from app.models import Group
from app.schemas import Comparison, ContextChips, ContextResult, Recommendation
from app.services import budget, group_service, lexicon_service, sense_service
from app.services.dict_service import DictHit
from app.services.textnorm import normalize
from app.settings import get_settings

log = logging.getLogger("alss.context")

REFERENCE_NOTE = "참고용"  # 추천 대응에는 반드시 '참고용' (이슈 리스트 2)


Role = Literal["now", "prev", "gen"]


def pick_groups(groups: dict[str, Group], src: list[str], tgt: list[str]) -> list[tuple[Role, str]]:
    """[(role, code)] 2개: 지금 조직 / 이전 직장. 없으면 세대로 대체."""

    def first(codes: list[str], axis: str) -> str | None:
        return next((c for c in codes if c in groups and groups[c].axis == axis), None)

    now = first(tgt, "org") or first(tgt, "gen")
    prev = first(src, "org") or first(src, "gen")
    picked: list[tuple[Role, str]] = []
    if now:
        picked.append(("now", now))
    if prev and prev != now:
        picked.append(("prev", prev))
    if len(picked) < 2:
        gen = first(src, "gen") or first(tgt, "gen")
        if gen and all(gen != c for _, c in picked):
            picked.append(("gen", gen))
    return picked[:2]


def _verdict_from_hit(h: DictHit) -> tuple[str, str]:
    m = h.meaning
    verdict = m.split("·")[0].split(",")[0].strip()
    if len(verdict) > 14:
        verdict = verdict[:14].rstrip() + "…"
    return verdict, m


def _fallback(picked: list[tuple[Role, str]], hint: dict[str, DictHit | None]) -> ContextResult:
    comps: list[Comparison] = []
    for role, code in picked:
        h = hint.get(code)
        if h:
            verdict, detail = _verdict_from_hit(h)
            comps.append(
                Comparison(group=code, verdict=verdict, detail=detail, basis="사전", polarity=h.polarity, role=role)
            )
        else:
            comps.append(
                Comparison(
                    group=code,
                    verdict="사전에 없음",
                    detail="AI가 연결되면 추정해 드려요",
                    basis="추정",
                    polarity=0,
                    role=role,
                )
            )
    now_pol = comps[0].polarity if comps else 0
    if now_pol < 0:
        rec = Recommendation(
            say="혹시 어려우시면 다른 방법으로 줄여서 진행해도 될까요? 언제쯤 결정되실지 여쭤봐도 될까요?",
            why=f"거절에 가까운 신호라 대안과 결정 시점을 함께 묻는 게 안전해요 ({REFERENCE_NOTE})",
        )
    elif now_pol > 0:
        rec = Recommendation(
            say="감사합니다! 진행 상황 공유드릴게요.", why=f"긍정 신호라 가볍게 받아도 돼요 ({REFERENCE_NOTE})"
        )
    else:
        rec = Recommendation(
            say="제가 이해한 게 맞는지 한 번만 확인해도 될까요?",
            why=f"뜻이 분명하지 않을 땐 확인 질문이 가장 안전해요 ({REFERENCE_NOTE})",
        )
    return ContextResult(comparisons=comps, recommendation=rec, chips=ContextChips())


async def _charge(db: AsyncSession, usage: dict[str, int]) -> None:
    if usage:
        await budget.record(db, usage.get("in", 0), usage.get("out", 0))
        await db.commit()


# 비교 카드 캐시: 같은 문장·집단이면 칩(관계·상황·분위기)이 바뀌어도 비교는 다시 만들지 않는다 (6.2)
_CACHE: OrderedDict[str, list[Comparison]] = OrderedDict()
_CACHE_MAX = 256


def _chips(relation: str | None, situation: str | None, mood: str | None, raw: dict[str, Any] | None) -> ContextChips:
    raw = raw or {}
    return ContextChips(
        relation=(relation or str(raw.get("relation") or "미지정"))[:20],
        situation=(situation or str(raw.get("situation") or "미지정"))[:20],
        mood=(mood or str(raw.get("mood") or "미지정"))[:20],
    )


def _rec(raw: dict[str, Any]) -> Recommendation | None:
    rec_raw = raw.get("recommendation") or {}
    say = str(rec_raw.get("say") or "").strip() if isinstance(rec_raw, dict) else ""
    why = str(rec_raw.get("why") or "").strip() if isinstance(rec_raw, dict) else ""
    if not say:
        return None
    if REFERENCE_NOTE not in why:
        why = f"{why} ({REFERENCE_NOTE})" if why else REFERENCE_NOTE
    return Recommendation(say=say[:200], why=why[:200])


async def explain(
    db: AsyncSession,
    text_raw: str,
    src: list[str],
    tgt: list[str],
    *,
    relation: str | None = None,
    situation: str | None = None,
    mood: str | None = None,
    llm: LLM,
) -> ContextResult:
    s = get_settings()
    groups = await group_service.by_code(db)
    unknown = [c for c in src + tgt if c not in groups]
    if unknown:
        raise ValueError(f"알 수 없는 집단: {', '.join(unknown)}")
    text, _ = normalize(text_raw)
    picked = pick_groups(groups, src, tgt)
    # 사전 조회 먼저 — 집단마다 따로 (그 집단의 sense). v2: 렉시콘 스포터 + sense 호환 함수
    index = await lexicon_service.get_index(db)
    all_hits = await sense_service.hits_for_groups(
        db, index, text, [c for _, c in picked], lexicon_service.spot_langs(groups, src + tgt)
    )
    hint: dict[str, DictHit | None] = {code: next((h for h in all_hits if h.group == code), None) for _, code in picked}

    if not llm.enabled or await budget.exceeded(db):  # 예산 가드 (LOS-6) — 해설도 사전 결과만
        res = _fallback(picked, hint)
        res.chips = _chips(relation, situation, mood, None)
        return res

    usage: dict[str, int] = {}
    key = json.dumps([text, picked], ensure_ascii=False)
    cached = _CACHE.get(key)
    if cached is not None and (relation or situation or mood):
        # 칩만 바뀜 → 추천 대응만 다시
        try:
            raw = await llm.complete_json(
                render(
                    "context_reco",
                    text=text,
                    comparisons=json.dumps([c.model_dump() for c in cached], ensure_ascii=False),
                    relation=relation or "미지정",
                    situation=situation or "미지정",
                    mood=mood or "미지정",
                ),
                name="context_reco",
                timeout=s.CONTEXT_TIMEOUT_S,
                temperature=s.LLM_TEMPERATURE_CONTEXT,
                max_tokens=s.LLM_MAX_TOKENS_CONTEXT,
                usage=usage,
            )
            rec = _rec(raw)
        except LLMError:
            rec = None
        if rec is None:
            rec = _fallback(picked, hint).recommendation
        await _charge(db, usage)
        return ContextResult(comparisons=cached, recommendation=rec, chips=_chips(relation, situation, mood, None))

    groups_json = [
        {
            "code": code,
            "label": groups[code].label,
            "style": groups[code].style,
            "dict_hint": {"term": h.term, "meaning": h.meaning, "polarity": h.polarity} if (h := hint[code]) else None,
        }
        for _, code in picked
    ]
    try:
        raw = await llm.complete_json(
            render(
                "context",
                text=text,
                groups=json.dumps(groups_json, ensure_ascii=False),
                relation=relation or "미지정",
                situation=situation or "미지정",
                mood=mood or "미지정",
            ),
            name="context",
            timeout=s.CONTEXT_TIMEOUT_S,
            temperature=s.LLM_TEMPERATURE_CONTEXT,
            max_tokens=s.LLM_MAX_TOKENS_CONTEXT,
            usage=usage,
        )
    except LLMError:
        res = _fallback(picked, hint)
        res.chips = _chips(relation, situation, mood, None)
        return res

    by_group = {c.get("group"): c for c in raw.get("comparisons") or [] if isinstance(c, dict)}
    raw_list = [c for c in raw.get("comparisons") or [] if isinstance(c, dict)]
    comps: list[Comparison] = []
    for i, (role, code) in enumerate(picked):
        c = by_group.get(code) or (raw_list[i] if i < len(raw_list) else {})
        h = hint[code]
        verdict = str(c.get("verdict") or "").strip()
        if not verdict:
            verdict, _ = _verdict_from_hit(h) if h else ("추정 어려움", "")
        try:
            pol = int(c.get("polarity", h.polarity if h else 0))
        except (TypeError, ValueError):
            pol = h.polarity if h else 0
        comps.append(
            Comparison(
                group=code,
                verdict=verdict[:30],
                detail=str(c.get("detail") or (h.meaning if h else ""))[:120],
                basis="사전" if h else "추정",  # 근거 표시는 모델 말이 아니라 사전 유무로 고정
                polarity=max(-1, min(1, pol)),
                role=role,
            )
        )
    rec = _rec(raw)
    if rec is None:
        res = _fallback(picked, hint)
        res.chips = _chips(relation, situation, mood, None)
        return res
    _CACHE[key] = comps
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    chips_raw = raw.get("chips") if isinstance(raw.get("chips"), dict) else {}
    await _charge(db, usage)
    log.info(
        json.dumps({"event": "context", "groups": [c for _, c in picked], "dict": [bool(hint[c]) for _, c in picked]})
    )
    return ContextResult(comparisons=comps, recommendation=rec, chips=_chips(relation, situation, mood, chips_raw))
