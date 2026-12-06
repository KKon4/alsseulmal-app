"""⑥ Verify/Rerank (ADR-008): LLM 후보 문장을 점수로 매기고 통과 여부를 정한다.

 (a) 뜻풀이 — 기존 gloss_detector 규칙
 (b) 출발 Slang 잔존 — 출력에 스포터를 다시 돌려, 한국어 상대 집단 모두에서 사용 비중 ≤ VERIFY_LEFTOVER_USAGE_MAX 이고
     계획한 상대 표현도 아닌 span (usage가 비면 '그 표현의 sense 집단이 상대 집단에 없음'으로 판정)
 (c) 뜻 보존 — 입력의 span을 뜻으로 바꾼 '표준어 풀이문'과 후보의 임베딩 코사인 ≥ VERIFY_MEANING_COS (임베딩 1회, 배치)
 (d) 슬롯 사용 — 검증 등가 표현이 있는데 하나도 안 썼는가 (REGEN_IF_DICT_UNUSED가 켜져 있을 때만 실패 사유)
 (e) 길이 — 비었거나 너무 짧으면 실패 (너무 길면 (a)가 잡는다)
점수 0~1 = 0.35·(a) + 0.25·(b) + 0.25·(c) + 0.15·(d). 임베딩이 없으면 (c)는 1.0으로 둔다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.ai import gloss_detector
from app.ai.embed import Embedder, cosine
from app.ai.spotter import LexiconIndex
from app.services.plan_service import Slot
from app.settings import get_settings

_WS = re.compile(r"\s+")


def _ns(s: str) -> str:
    return _WS.sub("", s)


@dataclass
class VerifyContext:
    text: str  # 정규화한 입력
    slots: list[Slot]
    kor_tgts: list[str]
    tgt: list[str]
    lang_codes: set[str]
    term_groups: dict[int, set[str]] = field(default_factory=dict)  # 출력에서 찾은 표현 → sense 집단 (usage가 빌 때)
    langs: set[str] = field(default_factory=lambda: {"ko"})  # 출력 재탐지에 켤 렉시콘 언어 (입력 탐지와 같게)
    ignored: set[int] = field(default_factory=set)  # LLM이 탐지 오류라고 한 표현 — 출력에 남아도 잔존이 아니다

    @property
    def planned(self) -> list[str]:
        return [_ns(p) for sl in self.slots for p in sl.planned_phrases()]

    @property
    def verified_phrases(self) -> list[str]:
        return [_ns(p) for sl in self.slots for p in sl.verified_phrases(self.kor_tgts)]

    @property
    def keys(self) -> list[str]:
        return [sl.resolved.span.surface for sl in self.slots] + [
            v for sl in self.slots for v in sl.resolved.sense.variants
        ]

    def paraphrase(self) -> str:
        """입력의 span을 그 sense의 짧은 뜻으로 바꾼 표준어 풀이문 (뜻 보존 비교의 기준)."""
        out, cur = [], 0
        for sl in sorted(self.slots, key=lambda x: x.resolved.span.start):
            sp = sl.resolved.span
            out.append(self.text[cur : sp.start])
            out.append(sl.resolved.sense.short_meaning)
            cur = sp.end
        out.append(self.text[cur:])
        return " ".join("".join(out).split())


@dataclass
class VerifyResult:
    phrase: str
    gloss: bool = False
    leftover: list[str] = field(default_factory=list)
    meaning_cos: float | None = None
    meaning_ok: bool = True
    slot_used: bool | None = None  # None = 검증 등가 표현이 없어 해당 없음
    length_ok: bool = True
    score: float = 0.0
    passed: bool = False
    reasons: list[str] = field(default_factory=list)

    def to_record(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 3),
            "passed": self.passed,
            "gloss": self.gloss,
            "leftover": self.leftover,
            "meaning_cos": None if self.meaning_cos is None else round(self.meaning_cos, 3),
            "slot_used": self.slot_used,
            "reasons": self.reasons,
        }


def is_gloss(phrase: str, ctx: VerifyContext) -> bool:
    eqs = [p for sl in ctx.slots for p in sl.planned_phrases()]
    foreign_only = all(g in ctx.lang_codes for g in ctx.tgt)
    if gloss_detector.is_gloss(phrase, ctx.text, ctx.keys, eqs, check_length=not foreign_only):
        return True
    meanings = [m for sl in ctx.slots for m in (sl.resolved.sense.meaning, sl.resolved.sense.short_meaning)]
    return gloss_detector.splices_meaning(phrase, meanings, eqs)  # 사전 뜻풀이 끼워 넣기 (템플릿·LLM 공통)


def leftover_terms(phrase: str, ctx: VerifyContext, index: LexiconIndex) -> list[str]:
    """출력에 남은 출발 집단 전용 표현. 외국어만 목표면 한국어 Slang 전부가 잔존이다.

    목표 언어의 표제어(lang_en_genz → 'en' 의 "he's cooking"·"mid")는 번역 결과 그 자체라 잔존이 아니다.
    """
    s = get_settings()
    planned = ctx.planned
    tgt_langs = {c.split("_")[1] for c in ctx.tgt if c in ctx.lang_codes and c.startswith("lang_")} - {"ko"}
    found: list[str] = []
    for sp in index.spot(phrase, fuzzy=False, langs=ctx.langs):
        f = _ns(sp.text)
        if any(f in p or p in f for p in planned if p) or any(_ns(sp.surface) in p for p in planned if p):
            continue  # 계획한 상대 표현 자체 (또는 그 일부)
        entry = index.entries.get(sp.term_id)
        if entry is None or sp.term_id in ctx.ignored:
            continue
        if not ctx.kor_tgts:
            if entry.lang not in tgt_langs:
                found.append(sp.surface)
            continue
        if entry.usage:
            if all(entry.usage.get(g, 0.0) <= s.VERIFY_LEFTOVER_USAGE_MAX for g in ctx.kor_tgts):
                found.append(sp.surface)
        else:
            groups = ctx.term_groups.get(sp.term_id, set())
            if not (groups & set(ctx.kor_tgts)):
                found.append(sp.surface)
    return list(dict.fromkeys(found))


def slot_used(phrase: str, ctx: VerifyContext) -> bool | None:
    eqs = ctx.verified_phrases
    if not eqs:
        return None
    p = _ns(phrase)
    return any(e and e in p for e in eqs)


def score_one(r: VerifyResult, ctx: VerifyContext) -> None:
    s = get_settings()
    meaning = 1.0
    if r.meaning_cos is not None:
        floor = s.CONF_COS_FLOOR
        meaning = max(0.0, min(1.0, (r.meaning_cos - floor) / (1 - floor) if floor > 0 else r.meaning_cos))
    slot = 1.0 if r.slot_used in (None, True) else 0.0
    r.score = round(
        0.35 * (0.0 if r.gloss else 1.0) + 0.25 * (0.0 if r.leftover else 1.0) + 0.25 * meaning + 0.15 * slot, 3
    )
    if not r.length_ok:
        r.reasons.append("length")
    if r.gloss:
        r.reasons.append("gloss")
    if r.leftover:
        r.reasons.append("leftover")
    if not r.meaning_ok:
        r.reasons.append("meaning")
    if r.slot_used is False and s.REGEN_IF_DICT_UNUSED:
        r.reasons.append("dict_unused")
    r.passed = not r.reasons


async def verify_candidates(
    phrases: list[str],
    ctx: VerifyContext,
    index: LexiconIndex,
    embedder: Embedder | None,
) -> list[VerifyResult]:
    """후보들을 한 번에 검증 (임베딩은 [풀이문, 후보…] 배치 1회). 임베딩 실패는 (c)를 건너뛴다."""
    s = get_settings()
    results = [VerifyResult(p) for p in phrases]
    for r in results:
        r.length_ok = len(_ns(r.phrase)) >= 2
        r.gloss = (not r.length_ok) or is_gloss(r.phrase, ctx)
        r.leftover = leftover_terms(r.phrase, ctx, index) if r.length_ok else []
        r.slot_used = slot_used(r.phrase, ctx)
    live = [r for r in results if r.length_ok]
    if embedder is not None and embedder.enabled and live and ctx.slots and s.VERIFY_MEANING_COS > 0:
        try:
            vecs = await embedder.embed([ctx.paraphrase()] + [r.phrase for r in live], kind="query")
            for r, v in zip(live, vecs[1:], strict=True):
                r.meaning_cos = cosine(vecs[0], v)
                r.meaning_ok = r.meaning_cos >= s.VERIFY_MEANING_COS
        except Exception:  # noqa: BLE001 — 임베딩 장애(타임아웃·인증)는 검증을 막지 않는다 (QA-1)
            pass
    for r in results:
        score_one(r, ctx)
    return results


def feedback(r: VerifyResult, ctx: VerifyContext) -> str:
    """실패 사유를 재생성 프롬프트에 붙일 한 단락으로."""
    notes = []
    if "gloss" in r.reasons or "length" in r.reasons:
        notes.append("설명문이었습니다. 설명 없이 그 집단의 한 문장으로.")
    if "leftover" in r.reasons:
        notes.append(f"출발 집단 표현({', '.join(r.leftover)})이 그대로 남았습니다. 상대 집단 말로 바꾸세요.")
    if "meaning" in r.reasons:
        notes.append("원래 뜻에서 벗어났습니다. 슬롯 계획의 뜻을 그대로 지키세요.")
    if "dict_unused" in r.reasons:
        notes.append("슬롯 계획의 검증된 상대 표현을 하나도 쓰지 않았습니다. 그 말을 그대로 넣으세요.")
    return f"\n\n이전 출력 '{r.phrase}'은(는) 실패했습니다: " + " ".join(notes) + " 다시."
