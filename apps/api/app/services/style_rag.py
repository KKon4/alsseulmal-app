"""④ Retrieve (ADR-008): 상대 집단 '말투' 증거와 출발 표현 증거를 모은다.

1. corpus_sents 하이브리드 — 출처는 corpus_sources.group_priors[tgt] ≥ STYLE_PRIOR_MIN 인 것만(CTE),
   (a) HNSW kNN(embedding ↔ 문장 임베딩, quality ≥ STYLE_MIN_QUALITY, 거리 ≤ STYLE_MAX_DISTANCE, k=STYLE_K)
   (b) 계획한 상대 표현(term_ids)이 든 문장 최대 STYLE_TERM_SENTS개 (GIN term_ids)
2. 시드 examples kNN (v1 rag_service) — 말뭉치가 비어 있는 동안에도 동작하도록 두 번째 출처로 유지
3. sense_evidence — 고른 sense마다 말뭉치 증거 문장 최대 STYLE_EVIDENCE_PER_SENSE개 (출발 표현 증거)
수백만 행 기준으로 인덱스가 있는 조건(source_id·embedding·term_ids·PK)만 쓴다. quality는 인덱스가 없어 kNN 뒤 필터다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embed import Embedder
from app.models import Group
from app.services import rag_service
from app.settings import get_settings

_SOURCES_CTE = """
    WITH src AS (
      SELECT cs.id, cs.code FROM corpus_sources cs
      WHERE cs.enabled
        AND EXISTS (SELECT 1 FROM jsonb_each_text(cs.group_priors) kv
                    WHERE kv.key = ANY(CAST(:tgt AS text[])) AND kv.value::float >= :pmin)
    )
"""

KNN_SQL = sql(
    _SOURCES_CTE
    + """
    SELECT s.text, src.code AS source, (s.embedding <=> CAST(:q AS vector)) AS dist
    FROM corpus_sents s JOIN src ON src.id = s.source_id
    WHERE s.embedding IS NOT NULL AND s.quality >= :qmin
    ORDER BY s.embedding <=> CAST(:q AS vector)
    LIMIT :k
    """
)

TERM_SQL = sql(
    _SOURCES_CTE
    + """
    SELECT s.text, src.code AS source
    FROM corpus_sents s JOIN src ON src.id = s.source_id
    WHERE s.term_ids && CAST(:ids AS int[]) AND s.quality >= :qmin
    ORDER BY s.quality DESC, s.id DESC
    LIMIT :n
    """
)

EVIDENCE_SQL = sql(
    """
    SELECT x.sense_id, x.text FROM (
      SELECT se.sense_id, cs.text, row_number() OVER (PARTITION BY se.sense_id ORDER BY se.weight DESC, cs.id) AS rn
      FROM sense_evidence se JOIN corpus_sents cs ON cs.id = se.sent_id
      WHERE se.sense_id = ANY(CAST(:ids AS int[]))
    ) x WHERE x.rn <= :n
    """
)


@dataclass
class Exemplar:
    text: str
    source: str  # corpus_sources.code 또는 'seed'
    group: str  # 라벨용 집단 코드 (시드 예문) 또는 ''
    similarity: float = 0.0
    situation: str = ""

    def prompt_line(self, groups: dict[str, Group]) -> str:
        g = groups.get(self.group)
        who = g.label if g else (self.source or self.group)
        where = self.situation or ("말뭉치" if self.source != "seed" else "상황 없음")
        return f"- ({where} · {who}) {self.text}"


@dataclass
class StyleBundle:
    exemplars: list[Exemplar] = field(default_factory=list)  # 상대 집단 말투 (말뭉치 + 시드)
    evidence: dict[int, list[str]] = field(default_factory=dict)  # sense_id -> 출발 표현 증거 문장

    @property
    def max_similarity(self) -> float:
        return max((e.similarity for e in self.exemplars), default=0.0)

    def prompt_block(self, groups: dict[str, Group]) -> str:
        return "\n".join(e.prompt_line(groups) for e in self.exemplars) if self.exemplars else "(없음)"


async def retrieve(
    db: AsyncSession,
    embedder: Embedder,
    text: str,
    qvec: list[float] | None,
    *,
    tgt: list[str],
    src: list[str],
    planned_term_ids: list[int],
    sense_ids: list[int],
) -> StyleBundle:
    """실패(임베딩·SQL)는 호출부가 begin_nested로 감싼다 — 검색이 안 돼도 번역은 계속 (QA-1)."""
    s = get_settings()
    out = StyleBundle()
    tgt_codes = list(dict.fromkeys(tgt))
    seen: set[str] = set()
    if qvec is not None:
        rows = (
            await db.execute(
                KNN_SQL,
                {
                    "tgt": tgt_codes,
                    "pmin": s.STYLE_PRIOR_MIN,
                    "q": str(qvec),
                    "qmin": s.STYLE_MIN_QUALITY,
                    "k": s.STYLE_K,
                },
            )
        ).mappings()
        for r in rows:
            d = float(r["dist"])
            if d <= s.STYLE_MAX_DISTANCE and r["text"] not in seen:
                seen.add(r["text"])
                out.exemplars.append(Exemplar(r["text"], r["source"], "", 1.0 - d))
    if planned_term_ids:
        rows = (
            await db.execute(
                TERM_SQL,
                {
                    "tgt": tgt_codes,
                    "pmin": s.STYLE_PRIOR_MIN,
                    "ids": planned_term_ids,
                    "qmin": s.STYLE_MIN_QUALITY,
                    "n": s.STYLE_TERM_SENTS,
                },
            )
        ).mappings()
        for r in rows:
            if r["text"] not in seen:
                seen.add(r["text"])
                out.exemplars.append(Exemplar(r["text"], r["source"], "", 0.0))
    # 시드 예문 (출발·상대 집단) — 말뭉치가 찰 때까지의 두 번째 출처. 유사도는 확신도의 증거 항에도 쓴다
    for e in await rag_service.search(db, embedder, text, src + tgt, k=s.RAG_K, qvec=qvec):
        if e.text not in seen:
            seen.add(e.text)
            out.exemplars.append(Exemplar(e.text, "seed", e.group, e.similarity, e.situation))
    if sense_ids:
        for r in (await db.execute(EVIDENCE_SQL, {"ids": sense_ids, "n": s.STYLE_EVIDENCE_PER_SENSE})).mappings():
            out.evidence.setdefault(r["sense_id"], []).append(r["text"])
    return out
