"""말뭉치에서 후보 표현 채굴 (ADR-008 3.2-2, 채굴 ②).

출처별로 문장 표본을 뽑아 kiwi 형태소열에서 (a) 미등록(OOV) 어간 (b) 사전에 없는 합성 줄임말('오운완'류)
(c) kiwi.extract_words 결과를 모아 빈도·출처별 빈도·집단 사용 비중·증거 문장(≤5, PII 제외)·점수를
term_candidates 에 upsert.
이미 slang_terms 에 있는 표현은 건너뛰고, 참고 사전 gloss 만 있던 후보에는 말뭉치 빈도·증거를 붙인다(병합).

사용: (apps/api에서) uv run python ../../data/scripts/mine_terms.py [--source CODE] [--sample 300000] [--top 30]
"""

import argparse
import asyncio
import json
import time

import _bootstrap  # noqa: F401
from sqlalchemy import select
from sqlalchemy import text as sql

from app.db import get_sessionmaker
from app.models import CorpusSource
from app.services import mining_service as ms
from app.settings import get_settings


async def main() -> None:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", help="corpus_sources.code (비면 문장이 있는 모든 출처)")
    ap.add_argument("--sample", type=int, default=s.MINE_SAMPLE)
    ap.add_argument("--top", type=int, default=30, help="끝에 점수 상위 N개 출력")
    ap.add_argument(
        "--count-glosses",
        type=int,
        default=0,
        metavar="N",
        help="참고 사전 후보 N개의 말뭉치 빈도·증거를 trgm ILIKE 로 직접 센다 (채굴 대신; 느리므로 따로 돌린다)",
    )
    ap.add_argument(
        "--min-chars", type=int, default=2, help="--count-glosses 에서 셀 최소 글자 수 (3 미만은 순차 탐색)"
    )
    args = ap.parse_args()
    async with get_sessionmaker()() as db:
        if args.count_glosses:
            t0 = time.monotonic()
            r = await ms.count_gloss_candidates(db, limit=args.count_glosses, min_chars=args.min_chars)
            print(json.dumps({"event": "counted_glosses", **r, "s": round(time.monotonic() - t0, 1)}), flush=True)
            n = await ms.rescore_gloss_candidates(db)
            print(json.dumps({"event": "rescored_gloss_only", "n": n}))
            return
        q = select(CorpusSource.id, CorpusSource.code)
        if args.source:
            q = q.where(CorpusSource.code == args.source)
        sources = (await db.execute(q)).all()
        if not sources:
            raise SystemExit(f"출처 없음: {args.source}")
        for sid, code in sources:
            t0 = time.monotonic()
            r = await ms.mine_source(db, sid, sample=args.sample)
            print(
                json.dumps(
                    {"event": "mined", "source": code, **r, "s": round(time.monotonic() - t0, 1)}, ensure_ascii=False
                ),
                flush=True,
            )
        n = await ms.rescore_gloss_candidates(db)
        print(json.dumps({"event": "rescored_gloss_only", "n": n}))
        junk = await ms.reject_junk(db)
        print(json.dumps({"event": "rejected_junk", **junk}, ensure_ascii=False))
        rows = (
            await db.execute(
                sql(
                    "SELECT surface, freq, score, jsonb_array_length(glosses) AS g, status FROM term_candidates "
                    "WHERE status = 'new' ORDER BY score DESC LIMIT :n"
                ),
                {"n": args.top},
            )
        ).all()
        print(f"\n상위 {len(rows)} 후보 (status=new):")
        for surface, freq, score, g, _status in rows:
            print(f"  {score:7.2f}  freq={freq:<6} gloss={g}  {surface}")
        counts = (await db.execute(sql("SELECT status, count(*) FROM term_candidates GROUP BY 1 ORDER BY 1"))).all()
        print("\n후보 상태:", {k: int(v) for k, v in counts})


if __name__ == "__main__":
    asyncio.run(main())
