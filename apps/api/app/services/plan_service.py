"""③ Plan (ADR-008): 고른 sense마다 상대 집단에서 쓸 표현 후보를 우선순위로 모은다.

 (a) equivalents — verified 먼저, 그다음 verified_level='auto'(검증 통과 LLM 산출)
 (b) 렉시콘 검색 — 상대 집단 사용 비중 usage[tgt] ≥ PLAN_TGT_USAGE_MIN(또는 주 사용 집단이 tgt)인 verified 표현 중
     term_embeddings가 이 sense의 뜻 임베딩에 가장 가까운 PLAN_TGT_K개 (pgvector 1회/슬롯·집단). **프롬프트 참고용만** —
     e5는 무관한 표현도 거리 0.14라 거리로 치환 가능 여부를 가릴 수 없다('나중에'→'손절각' 사고).
     템플릿 치환에는 안 쓴다
 (c) 표준어 뜻 — 마지막 수단
 (0) 고른 sense의 주 사용 집단이 이미 상대 집단이면 그 말 그대로 둔다(source='same')
외국어(axis=lang) 집단은 v1과 같다: 한국어 목표가 있으면 phrase는 한국어, 외국어 등가 표현은 foreign 맵으로.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Group
from app.services.sense_service import Resolved, parse_vector
from app.services.textnorm import core, nospace
from app.settings import get_settings

# 뜻 임베딩 = term_embeddings(출발 sense의 (term, group)) 또는 호출부가 넘긴 벡터
LEXICON_SQL = sql(
    """
    SELECT t.id AS term_id, t.surface, s.meaning, (te.embedding <=> CAST(:q AS vector)) AS dist
    FROM term_embeddings te
    JOIN slang_terms t ON t.id = te.term_id
    JOIN groups g ON g.id = te.group_id
    JOIN senses s ON s.term_id = te.term_id AND s.group_id = te.group_id
    WHERE te.embedding IS NOT NULL
      AND t.status IN ('seed', 'verified')
      AND t.id <> :tid
      AND (g.code = :tgt OR coalesce((t.usage ->> :tgt)::float, 0) >= :umin)
    ORDER BY te.embedding <=> CAST(:q AS vector)
    LIMIT :k
    """
)

TERM_VEC_SQL = sql(
    "SELECT embedding FROM term_embeddings "
    "WHERE term_id = :tid AND group_id = (SELECT id FROM groups WHERE code = :grp)"
)


@dataclass
class PlanCand:
    phrase: str
    source: str  # same | verified | auto | lexicon | meaning
    score: float  # 1.0 same/verified, 0.8 auto, 1-dist lexicon, 0.3 meaning
    term_id: int | None = None

    @property
    def substitutable(self) -> bool:
        """템플릿 치환에 넣어도 되는 후보 = 뜻이 보장된 것 (렉시콘 kNN은 프롬프트 참고용)."""
        return self.source in ("same", "verified", "auto", "meaning")


@dataclass
class Slot:
    resolved: Resolved
    candidates: dict[str, list[PlanCand]] = field(default_factory=dict)  # 한국어 tgt code -> 후보 (우선순위)
    foreign: dict[str, list[str]] = field(default_factory=dict)  # 외국어 tgt code -> 등가 표현

    @property
    def surface(self) -> str:
        return self.resolved.span.surface

    def verified_phrases(self, kor_tgts: list[str]) -> list[str]:
        return [c.phrase for g in kor_tgts for c in self.candidates.get(g, []) if c.source == "verified"]

    def best(self, kor_tgts: list[str]) -> PlanCand | None:
        """템플릿 치환용 최선 후보: 사용자가 고른 집단 순서대로, 치환 가능한 것 중 첫째."""
        for g in kor_tgts:
            for c in self.candidates.get(g, []):
                if c.substitutable:
                    return c
        return None

    def planned_phrases(self) -> list[str]:
        return [c.phrase for cs in self.candidates.values() for c in cs if c.source != "meaning"] + [
            p for ps in self.foreign.values() for p in ps
        ]

    def planned_term_ids(self) -> list[int]:
        return [c.term_id for cs in self.candidates.values() for c in cs if c.term_id is not None]

    def prompt_line(self, groups: dict[str, Group], kor_tgts: list[str], lang_tgts: list[str]) -> str:
        s = self.resolved.sense
        parts = [f"- [{self.resolved.span.text}] 뜻: {s.short_meaning}"]
        if s.nuance or s.register:
            parts.append(f"어감: {s.nuance or s.register}")
        if not s.verified:
            parts.append("상태: 미검증(참고만)")
        alts = [a.short_meaning for a, _ in self.resolved.alternatives[:2] if a.short_meaning != s.short_meaning]
        if alts:  # 뜻이 갈리는 표현 — 문맥으로 고르게 (큰 LLM은 이걸 잘 쓴다)
            parts.append(f"다른 뜻일 수도: {' / '.join(alts)}")
        for g in kor_tgts:
            cs = self.candidates.get(g, [])
            label = groups[g].label if g in groups else g
            marked = [
                f"{c.phrase}(그대로)"
                if c.source == "same"
                else c.phrase
                if c.source == "verified"
                else f"{c.phrase}(참고)"
                for c in cs
                if c.source != "meaning"
            ]
            parts.append(f"{label} 표현 후보: {' / '.join(marked) if marked else '(없음 — 뜻을 그 집단 말투로)'}")
        for g in lang_tgts:
            if self.foreign.get(g):
                label = groups[g].label if g in groups else g
                parts.append(f"{label}: {' / '.join(self.foreign[g])}")
        return " | ".join(parts)

    def to_record(self) -> dict[str, Any]:
        return {
            "surface": self.surface,
            "sense_id": self.resolved.sense.sense_id,
            "candidates": {g: [[c.phrase, c.source] for c in cs] for g, cs in self.candidates.items()},
            "foreign": self.foreign,
        }


async def _lexicon_candidates(
    db: AsyncSession, r: Resolved, tgt: str, qvec: list[float] | None, k: int
) -> list[PlanCand]:
    s = get_settings()
    q = qvec
    if q is None:
        row = (await db.execute(TERM_VEC_SQL, {"tid": r.sense.term_id, "grp": r.sense.group})).first()
        q = parse_vector(row[0]) if row else None
    if q is None:
        return []
    rows = (
        await db.execute(
            LEXICON_SQL, {"q": str(q), "tid": r.sense.term_id, "tgt": tgt, "umin": s.PLAN_TGT_USAGE_MIN, "k": k}
        )
    ).mappings()
    return [PlanCand(r_["surface"], "lexicon", round(1.0 - float(r_["dist"]), 4), r_["term_id"]) for r_ in rows]


async def build(
    db: AsyncSession,
    resolved: list[Resolved],
    tgt: list[str],
    lang_codes: set[str],
    *,
    meaning_vecs: dict[int, list[float]] | None = None,
    with_lexicon: bool = True,
) -> list[Slot]:
    """슬롯 계획. meaning_vecs = {sense_id: 뜻 임베딩} (호출부가 문장과 함께 한 번에 임베딩한 것)."""
    s = get_settings()
    kor_tgts = [g for g in tgt if g not in lang_codes]
    lang_tgts = [g for g in tgt if g in lang_codes]
    slots: list[Slot] = []
    for r in resolved:
        slot = Slot(r)
        for g in kor_tgts:
            cands: list[PlanCand] = []
            if r.sense.group == g:  # 이미 상대 집단의 말 — 그대로 둔다
                cands.append(PlanCand(r.span.text, "same", 1.0, r.sense.term_id))
            cands += [PlanCand(p, "verified", 1.0) for p in r.sense.phrases(g, "verified")]
            cands += [PlanCand(p, "auto", 0.8) for p in r.sense.phrases(g, "auto")]
            if with_lexicon and not any(c.source in ("same", "verified") for c in cands):  # 검증 표현이 없을 때만 kNN
                qv = (meaning_vecs or {}).get(r.sense.sense_id)
                cands += await _lexicon_candidates(db, r, g, qv, s.PLAN_TGT_K)
            cands.append(PlanCand(r.sense.short_meaning, "meaning", 0.3))
            slot.candidates[g] = cands
        for g in lang_tgts:
            ps = r.sense.phrases(g)
            if ps:
                slot.foreign[g] = ps
        slots.append(slot)
    return slots


def _least_overlap(options: list[str], chosen: list[str]) -> str | None:
    """이미 고른 표현과 글자가 가장 덜 겹치는 표현 ('물이 제대로 올랐네, 물이 올랐다' 같은 반복 방지)."""
    if not options:
        return None
    used = set("".join(chosen).replace(" ", ""))

    def overlap(p: str) -> float:
        cs = set(p.replace(" ", ""))
        return len(cs & used) / max(1, len(cs))

    return min(options, key=lambda p: (overlap(p), options.index(p)))


# 등가 표현이 '문장형'인지: 종결어미·문장부호로 끝나거나, 단어 ≥ 3이고 span이 입력 core의 절반 이상을 덮음
_ENDING_CHARS = set("네다어요지야군나라죠음임게걸데")
_ENDING_PUNCT = set(".?!~…")


def is_sentence_like(phrase: str, span_core_len: int, text_core_len: int) -> bool:
    p = phrase.strip()
    if len(core(p)) < 2:
        return False
    if p[-1] in _ENDING_PUNCT or p[-1] in _ENDING_CHARS:
        return True
    return len(p.split()) >= 3 and text_core_len > 0 and span_core_len / text_core_len >= 0.5


def _dedupe_adjacent(words: list[str]) -> list[str]:
    out: list[str] = []
    for w in words:
        if out and nospace(out[-1]) == nospace(w):
            continue
        out.append(w)
    return out


def _pick_foreign(options: list[str], chosen: list[str], span_core_len: int, text_core_len: int) -> str | None:
    """외국어 목표: 두 단어 이상(뜻을 담은) 등가 표현 우선. 'fr' 같은 추임새 하나만 있으면 span이 문장 대부분일 때만."""
    full = [o for o in options if len(o.split()) >= 2]
    if full:
        return _least_overlap(full, chosen)
    if options and text_core_len > 0 and span_core_len / text_core_len >= 0.5:
        return _least_overlap(options, chosen)
    return None


def build_from_spans(text: str, slots: list[Slot], tgt: list[str], lang_codes: set[str]) -> dict[str, Any]:
    """⑧ 템플릿 치환 (LLM 미호출·실패 시의 '사전 경로').

    - 조각형(명사구·짧은 표현) 등가 표현: 문장 속 span 자리에 바꿔 끼우고 나머지는 둔다.
      치환 뒤 인접 중복 어절은 하나로.
    - 문장형 등가 표현(종결어미·문장부호로 끝남, 또는 긴 표현이 문장 대부분을 덮음)이 하나라도 있으면 끼워 넣지 않고
      고른 표현만 ', '로 잇는다 ('점메추 좀 해줘' → '점심 뭐 먹을까? 좀 해줘' 방지).
    - 외국어만 목표면 외국어 등가 표현만 ', '로 (한국어 문장 속에 영어 조각을 끼우지 않는다).
    - 치환할 표현이 하나도 없으면 phrase는 빈 문자열 (원문을 그대로 돌려주지 않는다 — 원문 미저장 규칙).
    """
    kor_tgts = [g for g in tgt if g not in lang_codes]
    lang_tgts = [g for g in tgt if g in lang_codes]
    ordered = sorted(slots, key=lambda sl: sl.resolved.span.start)
    text_core_len = len(core(text))
    chosen: list[str] = []
    reps: list[tuple[Slot, str | None]] = []
    meanings: list[str] = []
    used_terms: list[str] = []
    foreign: dict[str, str] = {}
    join_mode = not kor_tgts
    for sl in ordered:
        sp = sl.resolved.span
        span_core_len = len(core(sp.text))
        if kor_tgts:
            options = [c.phrase for g in kor_tgts for c in sl.candidates.get(g, []) if c.substitutable]
            rep = _least_overlap(options, chosen)
            if rep and rep != sp.text and is_sentence_like(rep, span_core_len, text_core_len):
                join_mode = True
        else:
            rep = _pick_foreign(
                [p for g in lang_tgts for p in sl.foreign.get(g, [])], chosen, span_core_len, text_core_len
            )
        if rep:
            chosen.append(rep)
            used_terms.append(sl.surface)
        reps.append((sl, rep))
        meanings.append(sl.resolved.sense.short_meaning)
        if kor_tgts:
            for lg in lang_tgts:
                if sl.foreign.get(lg) and lg not in foreign:
                    foreign[lg] = sl.foreign[lg][0]
    changed = [r for sl, r in reps if r and r != sl.resolved.span.text]
    if not changed:
        phrase = ""
    elif join_mode:
        phrase = ", ".join(dict.fromkeys(changed))
    else:
        out, cursor = [], 0
        for sl, rep in reps:
            if rep:
                out.append(text[cursor : sl.resolved.span.start])
                out.append(rep)
                cursor = sl.resolved.span.end
        out.append(text[cursor:])
        phrase = " ".join(_dedupe_adjacent("".join(out).split()))
    first = ordered[0].resolved.sense if ordered else None
    return {
        "phrase": phrase,
        "meaning": " · ".join(dict.fromkeys(meanings)),
        "mood": "",
        "register": first.register if first else "",
        "foreign": foreign,
        "context_hint": "사전에 등록된 표현으로 바꿨어요" if phrase else "",
        "used_terms": used_terms,
        "key_terms": [sl.surface for sl in ordered],
        "template_phrases": list(
            dict.fromkeys(changed)
        ),  # 기록용: 원문 미저장이면 output.phrase에는 이것만 (_finalize가 뺀다)
    }
