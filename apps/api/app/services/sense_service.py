"""② Sense 선택 (ADR-008): 탐지된 span마다 그 표현의 뜻(sense) 후보를 모아 점수로 하나를 고른다.

점수 = SENSE_W_GROUP · (출발 집단 사용 비중; usage가 비면 sense.group ∈ src → 1.0, 아니면 0.4)
     + SENSE_W_CONTEXT · cos(문장 임베딩, sense.centroid) (둘 중 하나가 없으면 중립 0.5)
     + SENSE_W_STATUS · (seed·verified 1.0 / ai_candidate 0.5)
다의어('나중에' 20대 vs 개발팀)는 이걸로 가른다. 탐지는 집단과 무관하고 선택에서만 출발 집단을 가중한다 (진단 3).

v1 호출부(context_service·_finalize의 sources·matched_term_ids)가 쓰는 DictHit 모양은 Resolved.to_hit()로 그대로 만든다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embed import cosine
from app.ai.spotter import LexiconIndex, Span
from app.services.dict_service import DictHit
from app.services.textnorm import core
from app.settings import get_settings

SENSES_SQL = sql(
    """
    SELECT s.id AS sense_id, s.term_id, t.surface, t.variants, t.status, t.lang,
           g.code AS grp, s.meaning, s.register, s.polarity, s.nuance, s.usage, s.centroid
    FROM senses s
    JOIN slang_terms t ON t.id = s.term_id
    JOIN groups g ON g.id = s.group_id
    WHERE s.term_id = ANY(CAST(:ids AS int[])) AND s.audit <> 'implausible'
    ORDER BY s.term_id, s.id
    """
)

EQ_SQL = sql(
    """
    SELECT e.sense_id, g.code AS tgt, e.phrase, e.verified_level
    FROM equivalents e JOIN groups g ON g.id = e.target_group_id
    WHERE e.sense_id = ANY(CAST(:ids AS int[]))
    ORDER BY (e.verified_level <> 'verified'), e.adopted_count DESC, e.id
    """
)

EXAMPLES_SQL = sql(
    """
    SELECT x.sense_id, x.text FROM (
      SELECT sense_id, text, row_number() OVER (PARTITION BY sense_id ORDER BY id) AS rn
      FROM examples WHERE sense_id = ANY(CAST(:ids AS int[]))
    ) x WHERE x.rn <= 2
    """
)


@dataclass
class SenseCand:
    """표현 하나의 뜻 하나 (= senses 행) + 등가 표현·예문."""

    sense_id: int
    term_id: int
    term: str
    variants: list[str]
    status: str
    lang: str
    group: str
    meaning: str
    register: str
    polarity: int
    nuance: str = ""
    usage: dict[str, float] = field(default_factory=dict)
    centroid: list[float] | None = None
    equivalents: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # tgt -> [(phrase, level)]
    examples: list[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        return self.status in ("seed", "verified")

    @property
    def short_meaning(self) -> str:
        """표준어 풀이문·템플릿 치환에 쓰는 짧은 뜻 (첫 절)."""
        m = self.meaning.split("(")[0].split(",")[0].strip()
        return m or self.meaning

    def phrases(self, tgt: str, level: str | None = None) -> list[str]:
        return [p for p, lv in self.equivalents.get(tgt, []) if level is None or lv == level]


@dataclass
class Resolved:
    """span 하나에 고른 sense와 점수. alternatives는 (다른 sense, 점수) — 기록·디버그용."""

    span: Span
    sense: SenseCand
    score: float
    alternatives: list[tuple[SenseCand, float]] = field(default_factory=list)

    def to_hit(self) -> DictHit:
        s = self.sense
        return DictHit(
            term_id=s.term_id,
            sense_id=s.sense_id,
            term=s.term,
            variants=list(s.variants),
            group=s.group,
            status=s.status,
            meaning=s.meaning,
            register=s.register,
            polarity=s.polarity,
            sim=self.span.score,
            matched=[core(self.span.text)],
            equivalents={g: [p for p, _ in ps] for g, ps in s.equivalents.items()},
            start=self.span.start,
        )

    def to_record(self, *, with_text: bool) -> dict:
        """translations.output.v2.spans 한 칸. 원문 조각(text)은 save_original일 때만."""
        d = {
            "start": self.span.start,
            "end": self.span.end,
            "surface": self.span.surface,
            "match": self.span.match,
            "sense_id": self.sense.sense_id,
            "group": self.sense.group,
            "score": round(self.score, 3),
        }
        if with_text:
            d["text"] = self.span.text
        return d


def parse_vector(raw: object) -> list[float] | None:
    """raw SQL로 읽은 pgvector 값: 드라이버에 따라 문자열 '[0.1,…]'·numpy·list로 온다."""
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            return [float(x) for x in json.loads(raw)]
        except (ValueError, TypeError):
            return None
    if hasattr(raw, "tolist"):
        raw = raw.tolist()
    if isinstance(raw, list | tuple):
        try:
            return [float(x) for x in raw]
        except (TypeError, ValueError):
            return None
    return None


def _usage(raw: object) -> dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for k, v in raw.items():
        try:
            out[str(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return out


async def load(db: AsyncSession, term_ids: list[int]) -> dict[int, list[SenseCand]]:
    """표현 id들의 sense 전부 (+등가 표현, 예문 2개). SQL 3번."""
    ids = sorted(set(term_ids))
    if not ids:
        return {}
    by_sense: dict[int, SenseCand] = {}
    for r in (await db.execute(SENSES_SQL, {"ids": ids})).mappings():
        by_sense[r["sense_id"]] = SenseCand(
            sense_id=r["sense_id"],
            term_id=r["term_id"],
            term=r["surface"],
            variants=list(r["variants"] or []),
            status=r["status"],
            lang=r["lang"] or "ko",
            group=r["grp"],
            meaning=r["meaning"] or "",
            register=r["register"] or "",
            polarity=int(r["polarity"] or 0),
            nuance=r["nuance"] or "",
            usage=_usage(r["usage"]),
            centroid=parse_vector(r["centroid"]),
        )
    if by_sense:
        sids = list(by_sense)
        for r in (await db.execute(EQ_SQL, {"ids": sids})).mappings():
            by_sense[r["sense_id"]].equivalents.setdefault(r["tgt"], []).append((r["phrase"], r["verified_level"]))
        for r in (await db.execute(EXAMPLES_SQL, {"ids": sids})).mappings():
            by_sense[r["sense_id"]].examples.append(r["text"])
    out: dict[int, list[SenseCand]] = {}
    for c in by_sense.values():
        out.setdefault(c.term_id, []).append(c)
    return out


# 주 사용 집단이 출발 집단이면 최소 이만큼 (말뭉치 usage는 출처 사전확률 근사라 두 sense가 같은 값을 받기도 한다)
PRIMARY_GROUP_SHARE = 0.8


def group_share(c: SenseCand, src: list[str]) -> float:
    """출발 집단 사용 비중. 주 사용 집단 ∈ src면 PRIMARY_GROUP_SHARE 이상(usage 없으면 1.0), usage도 없고 아니면 0.4."""
    share = max(0.0, min(1.0, sum(c.usage.get(g, 0.0) for g in src))) if c.usage else 0.0
    if c.group in src:
        return max(share, PRIMARY_GROUP_SHARE if c.usage else 1.0)
    return share if c.usage else 0.4


def score(c: SenseCand, src: list[str], qvec: list[float] | None) -> float:
    s = get_settings()
    ctx = 0.5
    if qvec is not None and c.centroid is not None:
        ctx = max(0.0, min(1.0, cosine(qvec, c.centroid)))
    status = 1.0 if c.verified else 0.5
    v = s.SENSE_W_GROUP * group_share(c, src) + s.SENSE_W_CONTEXT * ctx + s.SENSE_W_STATUS * status
    return round(max(0.0, min(1.0, v)), 4)


def select(
    spans: list[Span], cands: dict[int, list[SenseCand]], src: list[str], qvec: list[float] | None
) -> list[Resolved]:
    """span마다 최고 점수 sense. sense가 하나도 없는 표현(이례적)은 건너뛴다."""
    out: list[Resolved] = []
    for sp in spans:
        cs = cands.get(sp.term_id) or []
        if not cs:
            continue
        # 동점이면 주 사용 집단이 출발 집단인 sense, 그다음 낮은 id
        scored = sorted(
            ((c, score(c, src, qvec)) for c in cs), key=lambda x: (-x[1], x[0].group not in src, x[0].sense_id)
        )
        best, best_score = scored[0]
        out.append(Resolved(sp, best, best_score, scored[1:]))
    return out


async def resolve(
    db: AsyncSession, spans: list[Span], src: list[str], qvec: list[float] | None = None
) -> list[Resolved]:
    cands = await load(db, [sp.term_id for sp in spans])
    return select(spans, cands, src, qvec)


async def hits_for_groups(
    db: AsyncSession, index: LexiconIndex, text: str, codes: list[str], langs: set[str] | None = None
) -> list[DictHit]:
    """context_service용 호환 함수: 문장에서 찾은 표현들의 sense 중 주어진 집단의 것을 DictHit로.

    v1 dict_service.lookup(cands, groups)와 같은 모양 — 집단마다 '그 집단의 뜻'을 따로 보기 위해
    선택을 하지 않고 집단별 sense를 전부 돌려준다.
    """
    spans = index.spot(text, langs=langs or {"ko"})
    cands = await load(db, [sp.term_id for sp in spans])
    hits: list[DictHit] = []
    for sp in spans:
        for c in cands.get(sp.term_id, []):
            if c.group in codes:
                hits.append(Resolved(sp, c, score(c, [c.group], None)).to_hit())
    return hits
