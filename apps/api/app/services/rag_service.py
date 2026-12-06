"""시드 예문 임베딩 검색 (명세 7장 4단계, 8.2): examples k=RAG_K, 코사인 거리 ≤ RAG_MAX_DISTANCE, 출발·상대 집단.

v2(ADR-008)에서는 services/style_rag가 말뭉치(corpus_sents)와 함께 두 번째 출처로 부른다.
term_embeddings 검색은 plan_service(상대 집단 표현 후보)로 옮겼다.
"""

from dataclasses import dataclass

from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embed import Embedder
from app.models import Group
from app.settings import get_settings

SEARCH_SQL = sql(
    """
    SELECT x.text, x.situation, g.code AS grp, t.surface,
           (x.embedding <=> CAST(:q AS vector)) AS dist
    FROM examples x
    JOIN senses s ON s.id = x.sense_id
    JOIN slang_terms t ON t.id = s.term_id
    JOIN groups g ON g.id = s.group_id
    WHERE x.embedding IS NOT NULL
      AND g.code = ANY(CAST(:groups AS text[]))
      AND t.status IN ('seed', 'verified')
    ORDER BY x.embedding <=> CAST(:q AS vector)
    LIMIT :k
    """
)


@dataclass
class ExampleHit:
    text: str
    situation: str
    group: str
    term: str
    distance: float

    @property
    def similarity(self) -> float:
        return 1.0 - self.distance

    def prompt_line(self, groups: dict[str, Group]) -> str:
        g = groups.get(self.group)
        who = g.label if g else self.group
        return f"- ({self.situation or '상황 없음'} · {who}) {self.text}"


async def query_vector(embedder: Embedder, text: str) -> list[float] | None:
    if not embedder.enabled:
        return None
    [q] = await embedder.embed([text], kind="query")
    return q


async def search(
    db: AsyncSession, embedder: Embedder, text: str, group_codes: list[str], k: int, qvec: list[float] | None = None
) -> list[ExampleHit]:
    s = get_settings()
    q = qvec if qvec is not None else await query_vector(embedder, text)
    if q is None:
        return []
    rows = (await db.execute(SEARCH_SQL, {"q": str(q), "groups": list(dict.fromkeys(group_codes)), "k": k})).mappings()
    hits = [
        ExampleHit(r["text"], r["situation"], r["grp"], r["surface"], float(r["dist"]))
        for r in rows
        if float(r["dist"]) <= s.RAG_MAX_DISTANCE
    ]
    return hits
