"""스크립트 공용: 비어 있는 임베딩 채우기."""

import _bootstrap  # noqa: F401
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embed import get_embedder
from app.models import Example, Sense, SlangTerm, TermEmbedding


async def embed_missing(db: AsyncSession, recompute_all: bool = False, batch: int = 64) -> int:
    emb = get_embedder()
    if not emb.enabled:
        print("임베딩 비활성 (EMBED_PROVIDER / 키 확인) — RAG 없이 사전 + LLM만 동작")
        return 0
    q = select(Example)
    if not recompute_all:
        q = q.where(Example.embedding.is_(None))
    rows = list((await db.execute(q.order_by(Example.id))).scalars())
    for i in range(0, len(rows), batch):
        chunk = rows[i : i + batch]
        vecs = await emb.embed([ex.text for ex in chunk], kind="passage")
        for ex, v in zip(chunk, vecs, strict=True):
            ex.embedding = v
        await db.commit()
    return len(rows)


async def embed_terms_missing(db: AsyncSession, recompute_all: bool = False, batch: int = 64) -> int:
    """term_embeddings: surface + ' : ' + meaning (7.3-4). (term, group)마다 하나."""
    emb = get_embedder()
    if not emb.enabled:
        return 0
    rows = (
        await db.execute(
            select(Sense, SlangTerm)
            .join(SlangTerm, SlangTerm.id == Sense.term_id)
            .where(SlangTerm.status.in_(("seed", "verified")))
            .order_by(Sense.id)
        )
    ).all()
    have = {(t, g) for t, g in (await db.execute(select(TermEmbedding.term_id, TermEmbedding.group_id))).all()}
    todo = [(s, t) for s, t in rows if recompute_all or (t.id, s.group_id) not in have]
    for i in range(0, len(todo), batch):
        chunk = todo[i : i + batch]
        vecs = await emb.embed([f"{t.surface} : {s.meaning}" for s, t in chunk], kind="passage")
        for (s, t), v in zip(chunk, vecs, strict=True):
            row = await db.get(TermEmbedding, (t.id, s.group_id))
            if row is None:
                db.add(TermEmbedding(term_id=t.id, group_id=s.group_id, embedding=v))
            else:
                row.embedding = v
        await db.commit()
    return len(todo)
