"""퀴즈 생성 (ADR-012): 우리 조직 사전의 표현 하나 → 퀴즈 카드 7종. LLM 호출 없음, 전부 사전 데이터.

- meaning  뜻 고르기      "{조직}에서 이 말의 뜻은?"           (앞면 표현, 보기 뜻 3)
- scene    상황극         "{상황} — 선배의 이 말, 무슨 뜻?"     (앞면 예문, 보기 뜻 3)
- cloze    빈칸           "빈칸에 들어갈 {조직} 말은?"          (앞면 예문의 표현을 ____, 보기 표현 3)
- vibe     눈치           "{조직}에서 이 말의 온도는?"           (보기 어감 3 — 같은 말도 조직마다 온도가 다르다)
- contrast 같은 말 다른 뜻 "{다른 집단}에서는 어떤 뜻?"          (보기: 다른 집단 뜻 / 우리 뜻 / 다른 표현 뜻)
- reverse  말 고르기      "{조직}에서는 이걸 뭐라고 하나요?"     (앞면 뜻, 보기 표현 3)
- phrase   우리 팀 말로는 "{조직} 말로는?"                     (앞면 다른 세대의 말, 보기 표현 3)
  Slang→Slang 출력은 데모에서 뺐지만 등가 표현은 이렇게 퀴즈 정답으로 산다 (ADR-011 §3).

오답은 같은 조직의 다른 표현에서 고르되 다른 주제를 우선해 비슷한 말(홀딩·킵)끼리 겹치지 않게 한다.
수위 높은 표현은 넣지 않는다. 카드의 extra에 퀴즈 종류와 정답 뒤 맥락(예문·상황·어감·다른 데서는)을 둔다.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Card
from app.services import group_service, safety_service
from app.services.textnorm import nospace

QUIZ_KINDS = ("meaning", "scene", "cloze", "vibe", "contrast", "reverse", "phrase")
QUIZ_LABEL = {
    "meaning": "단어 카드",
    "scene": "상황 카드",
    "cloze": "빈칸 카드",
    "vibe": "눈치 카드",
    "contrast": "같은 말 다른 뜻",
    "reverse": "말 고르기",
    "phrase": "우리 팀 말로는",
}
BLANK = "____"
N_OPTIONS = 3
# 어감(register) → 보기 문구·극성. 눈치 퀴즈의 보기는 극성이 다른 어감을 우선 섞는다
VIBE: dict[str, tuple[str, int]] = {
    "거절": ("사실상 거절", -1),
    "불만": ("불만 섞임", -1),
    "걱정": ("걱정·문제 상황", -1),
    "자조": ("자조·한숨", -1),
    "바쁨": ("바쁘다·급하다", -1),
    "비하": ("깎아내림", -1),
    "긍정": ("긍정·좋다는 뜻", 1),
    "감탄": ("감탄·잘됐다", 1),
    "칭찬": ("칭찬", 1),
    "친근": ("친근·편하게", 1),
    "농담": ("농담·가볍게", 0),
    "중립": ("중립·사실 전달", 0),
}

POOL_SQL = sql(
    """
    SELECT s.id AS sense_id, t.id AS term_id, t.surface, t.variants, t.freq,
           s.meaning, s.nuance, s.register, s.polarity, s.topic,
           g.code, g.label, g.id AS gid,
           COALESCE((SELECT json_agg(json_build_array(x.text, x.situation) ORDER BY x.id)
                     FROM examples x WHERE x.sense_id = s.id), '[]'::json) AS examples,
           COALESCE((SELECT json_agg(json_build_array(g2.label, s2.meaning, g2.code) ORDER BY g2.sort, g2.id)
                     FROM senses s2 JOIN groups g2 ON g2.id = s2.group_id
                     WHERE s2.term_id = t.id AND s2.id <> s.id
                       AND replace(s2.meaning, ' ', '') <> replace(s.meaning, ' ', '')), '[]'::json) AS others,
           COALESCE((SELECT json_agg(json_build_array(g3.code, g3.label, e.phrase) ORDER BY e.id)
                     FROM equivalents e JOIN groups g3 ON g3.id = e.target_group_id
                     WHERE e.sense_id = s.id AND g3.axis = 'gen'), '[]'::json) AS phrases
    FROM senses s
    JOIN slang_terms t ON t.id = s.term_id
    JOIN groups g ON g.id = s.group_id
    WHERE g.code = ANY(CAST(:codes AS text[])) AND t.status IN ('seed', 'verified') AND t.lang = 'ko'
      AND s.audit <> 'implausible'
    ORDER BY array_position(CAST(:codes AS text[]), g.code), s.topic, t.freq DESC, t.id
    """
)


@dataclass
class TermRow:
    sense_id: int
    term_id: int
    surface: str
    variants: list[str]
    meaning: str
    nuance: str
    register: str
    polarity: int
    topic: str
    group: str  # 조직 코드
    label: str  # 조직 라벨
    gid: int
    examples: list[tuple[str, str]] = field(default_factory=list)  # (문장, 상황)
    others: list[tuple[str, str, str]] = field(default_factory=list)  # (라벨, 뜻, 코드) — 뜻이 다른 다른 집단 sense
    phrases: list[tuple[str, str, str]] = field(default_factory=list)  # (세대 코드, 라벨, 말)

    def cloze_example(self) -> tuple[str, str, str] | None:
        """표현(또는 변이형)이 들어 있는 예문 → (빈칸 문장, 원문, 상황)."""
        forms = sorted({self.surface, *self.variants}, key=len, reverse=True)
        for text, sit in self.examples:
            for f in forms:
                if f and f in text:
                    return text.replace(f, BLANK, 1), text, sit
        return None

    def kinds(self) -> list[str]:
        """이 표현으로 만들 수 있는 퀴즈 종류 (선호 순)."""
        out = ["meaning"]
        if self.examples:
            out.append("scene")
        if self.cloze_example():
            out.append("cloze")
        if self.register in VIBE and self.register != "중립":
            out.append("vibe")
        if self.others:
            out.append("contrast")
        out.append("reverse")
        if self.phrases:
            out.append("phrase")
        return out


def _as_list(v: Any) -> list[Any]:
    return list(v) if isinstance(v, list) else []


async def load_pool(db: AsyncSession, codes: list[str]) -> list[TermRow]:
    """조직 사전(seed·verified, 한국어) 전부. 수위 높은 표현·뜻은 뺀다."""
    if not codes:
        return []
    rows: list[TermRow] = []
    for r in (await db.execute(POOL_SQL, {"codes": codes})).mappings():
        if safety_service.is_explicit(r["surface"]) or safety_service.is_explicit(r["meaning"]):
            continue
        rows.append(
            TermRow(
                sense_id=int(r["sense_id"]),
                term_id=int(r["term_id"]),
                surface=r["surface"],
                variants=list(r["variants"] or []),
                meaning=r["meaning"] or "",
                nuance=r["nuance"] or "",
                register=r["register"] or "중립",
                polarity=int(r["polarity"] or 0),
                topic=r["topic"] or "",
                group=r["code"],
                label=group_service.short_label(r["label"]),
                gid=int(r["gid"]),
                examples=[(str(x[0]), str(x[1] or "")) for x in _as_list(r["examples"]) if x and x[0]],
                others=[(str(o[0]), str(o[1]), str(o[2])) for o in _as_list(r["others"]) if o and o[1]],
                phrases=[(str(p[0]), str(p[1]), str(p[2])) for p in _as_list(r["phrases"]) if p and p[2]],
            )
        )
    return rows


def _distractors(row: TermRow, pool: list[TermRow], n: int, key: str) -> list[TermRow]:
    """같은 조직의 다른 표현 n개: 다른 주제 우선, 같은 극성 우선(너무 쉬운 오답 방지), 뜻·표현이 겹치지 않게."""
    seen = {nospace(getattr(row, key))}
    cands: list[TermRow] = []
    for x in pool:
        if x.group != row.group or x.term_id == row.term_id:
            continue
        v = nospace(getattr(x, key))
        if not v or v in seen:
            continue
        seen.add(v)
        cands.append(x)
    random.shuffle(cands)
    cands.sort(key=lambda x: (x.topic == row.topic, x.polarity != row.polarity))
    return cands[:n]


def _options(correct: str, wrongs: list[str]) -> list[dict[str, Any]]:
    opts = [{"text": correct[:120], "correct": True}] + [{"text": w[:120], "correct": False} for w in wrongs]
    random.shuffle(opts)
    return opts


def _extra(row: TermRow, kind: str, example: tuple[str, str] | None, other: tuple[str, str, str] | None) -> dict:
    ex = example or (row.examples[0] if row.examples else ("", ""))
    return {
        "quiz": kind,
        "term_id": row.term_id,
        "sense_id": row.sense_id,
        "group": row.group,
        "topic": row.topic,
        "example": ex[0],
        "situation": ex[1],
        "nuance": row.nuance,
        "other": {"label": other[0], "meaning": other[1]} if other else None,
    }


def build(
    row: TermRow,
    kind: str,
    pool: list[TermRow],
    *,
    user_id: int,
    gen_gids: dict[str, int] | None = None,
    due_at: datetime | None = None,
) -> Card | None:
    """표현 하나로 퀴즈 카드 하나 (저장 전 객체). 재료가 모자라면 None.

    gen_gids: 세대 코드 → group id (phrase 카드 라벨 '50대 말 → 개발팀 말'용).
    """
    if kind not in row.kinds():
        return None
    front, meaning, question, options, explanation = row.surface, row.meaning, "", [], ""
    example: tuple[str, str] | None = None
    other: tuple[str, str, str] | None = row.others[0] if row.others else None
    src_gid: int | None = None

    if kind in ("meaning", "scene"):
        ws = _distractors(row, pool, N_OPTIONS - 1, "meaning")
        if not ws:
            return None
        options = _options(row.meaning, [w.meaning for w in ws])
        explanation = f"‘{ws[0].meaning[:60]}’는 ‘{ws[0].surface}’의 뜻"
        if kind == "meaning":
            question = f"{row.label}에서 이 말의 뜻은?"
        else:
            example = row.examples[0]
            front = example[0]
            question = f"{row.label} 선배의 이 말, 무슨 뜻일까요?"
    elif kind == "cloze":
        cz = row.cloze_example()
        ws = _distractors(row, pool, N_OPTIONS - 1, "surface")
        if cz is None or not ws:
            return None
        front, example = cz[0], (cz[1], cz[2])
        question = f"빈칸에 들어갈 {row.label} 말은?"
        options = _options(row.surface, [w.surface for w in ws])
        explanation = f"‘{ws[0].surface}’는 {ws[0].meaning[:60]}"
    elif kind == "vibe":
        right = VIBE[row.register]
        palette = [(k, v) for k, v in VIBE.items() if k != row.register]
        random.shuffle(palette)
        palette.sort(key=lambda kv: kv[1][1] == right[1])  # 극성이 다른 어감 먼저
        wrongs = [v[0] for _, v in palette[: N_OPTIONS - 1]]
        question = f"{row.label}에서 이 말의 온도는?"
        options = _options(right[0], wrongs)
        explanation = f"어감: {row.nuance[:80]}" if row.nuance else f"‘{row.surface}’는 {right[0]} 쪽이에요"
    elif kind == "contrast":
        if other is None:
            return None
        ws = [w for w in _distractors(row, pool, N_OPTIONS, "meaning") if nospace(w.meaning) != nospace(other[1])]
        question = f"{other[0]}에서는 어떤 뜻?"
        wrongs = [row.meaning] + ([ws[0].meaning] if ws else [])
        options = _options(other[1], wrongs)
        explanation = f"‘{row.meaning[:60]}’은 {row.label}에서의 뜻"
    elif kind == "reverse":
        ws = _distractors(row, pool, N_OPTIONS - 1, "surface")
        if not ws:
            return None
        front = row.meaning
        question = f"{row.label}에서는 이걸 뭐라고 하나요?"
        options = _options(row.surface, [w.surface for w in ws])
        explanation = f"‘{ws[0].surface}’는 {ws[0].meaning[:60]}"
    elif kind == "phrase":
        ws = _distractors(row, pool, N_OPTIONS - 1, "surface")
        if not ws:
            return None
        code, label, phrase = next((p for p in row.phrases if p[0] == "gen50"), row.phrases[0])
        front = phrase
        question = f"{row.label} 말로는?"
        options = _options(row.surface, [w.surface for w in ws])
        explanation = f"{group_service.short_label(label)}의 ‘{phrase}’ = {row.label}의 ‘{row.surface}’"
        src_gid = (gen_gids or {}).get(code)
    return Card(
        user_id=user_id,
        kind="word",
        front=front.strip()[:200],
        meaning=meaning.strip()[:200],
        question=question[:100],
        options=options,
        explanation=explanation[:200],
        src_group_id=src_gid,
        tgt_group_id=row.gid,
        extra=_extra(row, kind, example, other),
        **({"due_at": due_at} if due_at is not None else {}),
    )
