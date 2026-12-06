"""임베딩 작업 (7.3-4): surface + ' : ' + meaning → term_embeddings, 예문 → examples.embedding. 바뀐 것만."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embed import get_embedder
from app.models import Example, Job, Sense, SlangTerm, TermEmbedding
from app.services import jobs


async def embed_term(db: AsyncSession, term_id: int) -> int:
    emb = get_embedder()
    if not emb.enabled:
        return 0
    term = await db.get(SlangTerm, term_id)
    if term is None:
        return 0
    senses = list((await db.execute(select(Sense).where(Sense.term_id == term.id))).scalars())
    n = 0
    if senses:
        vecs = await emb.embed([f"{term.surface} : {s.meaning}" for s in senses], kind="passage")
        for s, v in zip(senses, vecs, strict=True):
            row = await db.get(TermEmbedding, (term.id, s.group_id))
            if row is None:
                db.add(TermEmbedding(term_id=term.id, group_id=s.group_id, embedding=v))
            else:
                row.embedding = v
            n += 1
    exs = list(
        (
            await db.execute(
                select(Example).where(Example.sense_id.in_([s.id for s in senses] or [0]), Example.embedding.is_(None))
            )
        ).scalars()
    )
    if exs:
        for ex, v in zip(exs, await emb.embed([e.text for e in exs], kind="passage"), strict=True):
            ex.embedding = v
            n += 1
    return n


@jobs.register("embed", retries=2, backoff_s=3.0)
async def _embed_job(db: AsyncSession, job: Job) -> dict:
    return {"embedded": await embed_term(db, int(job.payload["term_id"]))}
