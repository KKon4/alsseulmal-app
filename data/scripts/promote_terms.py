"""초안 → 렉시콘 승격 (ADR-008 3.2-3, 채굴 ④).

drafted 후보를 점수 순으로 slang_terms/senses/examples/sense_evidence 에 넣는다
(규칙은 mining_service.promote_candidate).
- 참고 사전 gloss + confidence ≥ MINE_AUTO_VERIFY_MIN_CONF → status=verified, source=사전, senses.gloss_source=사전
- 아니면 status=ai_candidate, source=corpus (사전 화면 비노출, /admin/verify 대상)
- 시드·사람 검증 뜻은 절대 덮어쓰지 않는다. 같은 집단 sense가 있으면 증거·변이형만 붙인다.
끝나면 기존 문장 재탐지(trgm ILIKE, 새 표현 ≤300개일 때) → 통계·usage·증거·centroid → term_embeddings → 인덱스 무효화.

빠른 경로 --fast-gloss: 참고 사전 gloss 가 있고 말뭉치 빈도 ≥ MINE_MIN_FREQ(영어는 gloss 만으로)인 new 후보를 LLM 없이
  gloss 첫 문장으로 ai_candidate(source='gloss', confidence 0.5)로 올린다. 뒤에 LLM 초안이 나오면 promote 가 덮어쓴다.
  수천 개가 한 번에 생기면 재탐지는 생략되니 tag_corpus.py --retag-all 로 전체를 다시 태깅한다.
루프 --loop: 초안이 --every 건 쌓이거나 --minutes 분이 지나면 자동으로 승격(+fast-gloss)을 돈다.

사용: (apps/api에서) uv run python ../../data/scripts/promote_terms.py [--limit 200] [--dry-run] [--min-confidence 0]
      [--no-retag] [--fast-gloss [--fast-limit N]] [--loop [--every 200] [--minutes 20]] | --undo-source namuwiki
"""

import argparse
import asyncio
import json
import time
from collections import Counter

import _bootstrap  # noqa: F401
from sqlalchemy import func, select
from sqlalchemy import text as sql
from sqlalchemy.exc import SQLAlchemyError

from app.db import get_sessionmaker
from app.models import TermCandidate
from app.services import mining_service as ms


def _log(**kw: object) -> None:
    print(json.dumps({"ts": int(time.time()), **kw}, ensure_ascii=False), flush=True)


async def run_once(db, args: argparse.Namespace) -> set[int]:
    """초안 승격 (+ fast-gloss). 새로 만든/갱신한 표현 id 를 돌려준다."""
    results: list[ms.PromoteResult] = []
    new_term_ids: set[int] = set()
    rows = list(
        (
            await db.execute(
                select(TermCandidate)
                .where(TermCandidate.status == "drafted")
                .order_by(TermCandidate.score.desc(), TermCandidate.id)
                .limit(args.limit)
            )
        ).scalars()
    )
    for c in rows:
        conf = float((c.draft or {}).get("confidence", 0.0))
        if conf < args.min_confidence:
            continue
        r = await ms.promote_candidate(db, c, dry_run=args.dry_run)
        results.append(r)
        if r.term_id is not None and r.action in ("created", "sense_added", "upgraded"):
            new_term_ids.add(r.term_id)
    fast: list[ms.PromoteResult] = []
    if args.fast_gloss:
        for c in await ms.fast_gloss_candidates(db, limit=args.fast_limit, include_en=args.fast_gloss_en):
            r = await ms.promote_fast_gloss(db, c, dry_run=args.dry_run)
            fast.append(r)
            if r.term_id is not None and r.action == "created":
                new_term_ids.add(r.term_id)
    if not args.dry_run and new_term_ids:
        # fast-gloss 로 수천 개가 생기면 표현별 ILIKE 재탐지는 너무 느리다 → 그때는 tag_corpus.py --retag-all 로
        retag = not args.no_retag and len(new_term_ids) <= 300
        fin = await ms.finish_promotion(db, new_term_ids, retag=retag)
        _log(event="finished", retag=retag, new_terms=len(new_term_ids), **fin)
    by_action = Counter(r.action for r in results)
    by_status = Counter(f"{r.status}/{r.source}" for r in results if r.action in ("created", "upgraded"))
    print(
        f"\n{'DRY RUN  ' if args.dry_run else ''}승격 결과: {dict(by_action)}  (created/upgraded → {dict(by_status)})"
    )
    if fast:
        print(f"fast-gloss: {dict(Counter(r.action for r in fast))}")
    print(f"{'표현':<16} {'동작':<12} {'상태':<13} {'출처':<11} {'집단':<13} 뜻")
    for r in results + [r for r in fast if r.action == "created"][:40]:
        head = f"{r.surface[:15]:<16} {r.action:<12} {r.status:<13} {r.source:<11} {r.group:<13}"
        print(f"{head} {r.meaning[:40]}  {r.note}")
    counts = (
        await db.execute(sql("SELECT status, source, count(*) FROM slang_terms GROUP BY 1, 2 ORDER BY 1, 2"))
    ).all()
    print("\nslang_terms:", [(a, b, int(c)) for a, b, c in counts], flush=True)
    return new_term_ids


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--min-confidence", type=float, default=0.0, help="초안 confidence 하한 (이하는 남겨 둔다)")
    ap.add_argument(
        "--no-retag",
        action="store_true",
        help="기존 문장 재탐지 생략 (tag_corpus --loop 가 돌고 있으면 그쪽이 새 문장은 처리)",
    )
    ap.add_argument(
        "--undo-source", help="이 source 로 승격된 표현을 지우고 후보를 drafted 로 되돌린다 (시드·사람 검증은 제외)"
    )
    ap.add_argument(
        "--purge-standard", action="store_true", help="승격된 채굴 표현 중 표준어 판정분·시드에 덧붙은 sense 제거"
    )
    ap.add_argument(
        "--purge-derogatory",
        action="store_true",
        help="register '비하' + 인물·진영·팬덤 단서가 있는 채굴 표현 제거 (--dry-run 이면 목록만)",
    )
    ap.add_argument(
        "--revive-junk", action="store_true", help="게이트 규칙 변경 뒤 'junk:*' 거절 후보를 재평가해 new 로"
    )
    ap.add_argument("--fast-gloss", action="store_true", help="gloss-only 후보를 LLM 없이 ai_candidate 로 즉시 승격")
    ap.add_argument("--fast-limit", type=int, default=5000)
    ap.add_argument(
        "--fast-gloss-en",
        action="store_true",
        help="영어 wiktionary 후보도 빈도 없이 포함 (일반 단어 수만 개 — 기본 꺼짐)",
    )
    ap.add_argument("--loop", action="store_true", help="초안 --every 건 또는 --minutes 분마다 자동 승격")
    ap.add_argument("--every", type=int, default=200)
    ap.add_argument("--minutes", type=float, default=20.0)
    args = ap.parse_args()
    async with get_sessionmaker()() as db:
        if args.undo_source:
            n = await ms.undo_source(db, args.undo_source)
            print(json.dumps({"event": "undone", "source": args.undo_source, "terms": n}))
            return
        if args.revive_junk:
            revived = await ms.revive_junk(db)
            _log(event="revived", n=len(revived), surfaces=revived)
            if not (args.loop or args.fast_gloss or args.purge_standard or args.purge_derogatory):
                return
        if args.purge_derogatory:
            surfaces = await ms.purge_derogatory(db, dry_run=args.dry_run)
            _log(event="purge_derogatory", dry_run=args.dry_run, n=len(surfaces), surfaces=surfaces)
            if not args.loop and not args.fast_gloss and not args.purge_standard:
                return
        if args.purge_standard:
            _log(event="purged", **(await ms.purge_standard_terms(db)))
            if not args.loop and not args.fast_gloss:
                return
        if not args.loop:
            await run_once(db, args)
            return
        last = time.monotonic()
        while True:
            n_drafted = int(
                (await db.execute(select(func.count()).where(TermCandidate.status == "drafted"))).scalar() or 0
            )
            due = n_drafted >= args.every or time.monotonic() - last >= args.minutes * 60
            if due and (n_drafted > 0 or args.fast_gloss):
                _log(event="promote_run", drafted=n_drafted)
                try:
                    await run_once(db, args)
                except SQLAlchemyError as e:  # 교착·연결 오류에 루프가 죽지 않게 — 다음 주기에 다시
                    await db.rollback()
                    _log(event="promote_error", error=type(e).__name__, retry_in_s=120)
                    await asyncio.sleep(120)
                last = time.monotonic()
            await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
