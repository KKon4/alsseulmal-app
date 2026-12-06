"""말뭉치 문장에 렉시콘 표현 태깅 (ADR-008 3.2-4, 채굴 ①).

tagged_at IS NULL 인 corpus_sents 를 id 순으로 배치로 집어
  Spot(LexiconIndex) → term_ids / tagged_at → term_stats 누적 → 표현이 든 문장만 임베딩(passage)
  → N배치마다 터치된 표현의 통계·사용 비중(slang_terms.usage/freq, senses.usage)·sense_evidence·centroid 갱신.
렉시콘(slang_terms 개수·max id)이 바뀌면 인덱스를 다시 만든다. 용량 상한(CORPUS_MAX_GB×0.9)에 닿으면 임베딩만 멈춘다.
재개 가능: 중간에 죽어도 tagged_at 이 없는 문장부터 다시.

사용: (apps/api에서) uv run python ../../data/scripts/tag_corpus.py [--source CODE] [--batch 2000] [--max N] [--loop]
      [--idle 30] [--refresh-every 10] [--no-embed] [--fuzzy] [--embed-only]
병렬: 배치를 FOR UPDATE SKIP LOCKED 로 집으므로 같은 명령을 여러 개 띄워도 된다. CPU가 임베딩을 못 따라가면
      태깅은 --no-embed 로 빨리 끝내고(≈1000문장/s) --embed-only 프로세스가 표현이 든 문장만 뒤에서 채운다.
"""

import argparse
import asyncio
import json
import os
import sys
import time

import _bootstrap  # noqa: F401
from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.exc import SQLAlchemyError

from app.db import get_sessionmaker
from app.models import CorpusSource
from app.services import mining_service as ms
from app.settings import get_settings


def _log(**kw: object) -> None:
    print(json.dumps({"ts": int(time.time()), **kw}, ensure_ascii=False), flush=True)


async def _save_state(db, stats: dict) -> None:
    await db.execute(
        sql(
            """
            INSERT INTO collect_state (source_code, cursor, stats, updated_at)
            VALUES ('mining:tag', '{}'::jsonb, CAST(:st AS jsonb), now())
            ON CONFLICT (source_code) DO UPDATE SET stats = CAST(:st AS jsonb), updated_at = now()
            """
        ),
        {"st": json.dumps(stats, ensure_ascii=False)},
    )
    await db.commit()


async def retag_all(chunk: int = 200_000) -> None:
    """모든 문장의 tagged_at 을 비운다 — id 구간별로 나눠 커밋(한 문장 UPDATE 는 돌고 있는 태거와 교착·장시간 잠금)."""
    total = 0
    async with get_sessionmaker()() as db:
        max_id = int((await db.execute(sql("SELECT coalesce(max(id), 0) FROM corpus_sents"))).scalar() or 0)
        lo = 0
        while lo <= max_id:
            hi = lo + chunk - 1
            for attempt in range(5):
                try:
                    r = await db.execute(
                        sql(
                            "UPDATE corpus_sents SET tagged_at = NULL "
                            "WHERE id BETWEEN :a AND :b AND tagged_at IS NOT NULL"
                        ),
                        {"a": lo, "b": hi},
                    )
                    await db.commit()
                    total += int(getattr(r, "rowcount", 0) or 0)
                    break
                except SQLAlchemyError as e:
                    await db.rollback()
                    _log(event="retag_all.retry", lo=lo, attempt=attempt, error=type(e).__name__)
                    await asyncio.sleep(2 + attempt)
            lo = hi + 1
    _log(event="retag_all", reset=total, max_id=max_id)


async def embed_only(args: argparse.Namespace) -> None:
    totals = {"rows": 0, "embedded": 0, "batches": 0, "started": int(time.time())}
    touched: set[int] = set()
    async with get_sessionmaker()() as db:
        _log(event="start", mode="embed_only", batch=args.batch, loop=args.loop)
        while True:
            if ms.over_load():  # 서버 80% 상한 — 다른 작업(수집·번역)을 밀어내지 않게 잠시 쉼
                _log(event="load_wait", mode="embed_only", loadavg=round(os.getloadavg()[0], 1))
                await asyncio.sleep(20)
                continue
            rows = await ms.fetch_unembedded(db, limit=args.batch)
            if not rows:
                if touched:
                    await ms.refresh_terms(db, touched)
                    _log(event="refresh", terms=len(touched))
                    touched.clear()
                await _save_state(db, {**totals, "mode": "embed_only", "idle": True})
                if not args.loop:
                    break
                await asyncio.sleep(args.idle)
                continue
            t0 = time.monotonic()
            try:
                res = await ms.embed_rows(db, rows)
            except SQLAlchemyError as e:
                await db.rollback()
                _log(event="db_error", mode="embed_only", error=type(e).__name__, retry_in=5)
                await asyncio.sleep(5)
                continue
            dt = time.monotonic() - t0
            if res.embed_blocked:
                _log(
                    event="embed_blocked",
                    gb=res.gb,
                    cap_gb=get_settings().CORPUS_MAX_GB,
                    note="용량 상한 — 임베딩 중단",
                )
                break
            totals["rows"] += res.n_rows
            totals["embedded"] += res.n_embedded
            totals["batches"] += 1
            touched |= res.touched_terms
            _log(
                event="embed_batch",
                rows=res.n_rows,
                sents_per_s=round(res.n_rows / dt) if dt > 0 else None,
                ms_embed=res.ms_embed,
                ms_db=res.ms_db,
                last_id=rows[-1].id,
                gb=res.gb,
                total=totals["rows"],
            )
            if totals["batches"] % args.refresh_every == 0 and touched:
                try:
                    await ms.refresh_terms(db, touched)
                    _log(event="refresh", terms=len(touched))
                except SQLAlchemyError as e:
                    await db.rollback()
                    _log(event="refresh_error", mode="embed_only", error=type(e).__name__, terms=len(touched))
                touched.clear()
            if args.max and totals["rows"] >= args.max:
                if touched:
                    await ms.refresh_terms(db, touched)
                break
    _log(event="done", **totals)


async def main() -> None:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", help="corpus_sources.code (비면 전체)")
    ap.add_argument("--batch", type=int, default=s.MINE_TAG_BATCH)
    ap.add_argument("--max", type=int, default=0, help="이번 실행에서 처리할 최대 문장 수 (0=무제한)")
    ap.add_argument("--loop", action="store_true", help="문장이 더 없으면 --idle 초 쉬고 다시 (수집기와 같이 돌릴 때)")
    ap.add_argument("--idle", type=float, default=30.0)
    ap.add_argument("--refresh-every", type=int, default=10, help="N배치마다 통계·사용 비중·증거 갱신")
    ap.add_argument("--no-embed", action="store_true")
    ap.add_argument("--fuzzy", action="store_true", help="오타 허용 탐지 (느리고 과탐지 위험, 기본 꺼짐)")
    ap.add_argument("--embed-only", action="store_true", help="태깅은 하지 않고 표현이 든 문장의 빈 임베딩만 채운다")
    ap.add_argument(
        "--retag-all",
        action="store_true",
        help="모든 문장의 tagged_at 을 비워 처음부터 다시 태깅 (대량 승격 뒤; 임베딩은 유지)",
    )
    args = ap.parse_args()
    if args.retag_all:
        await retag_all()
    if args.embed_only:
        await embed_only(args)
        return

    totals = {"rows": 0, "with_terms": 0, "embedded": 0, "batches": 0, "started": int(time.time())}
    touched: set[int] = set()
    async with get_sessionmaker()() as db:
        source_id = None
        if args.source:
            source_id = (await db.execute(select(CorpusSource.id).where(CorpusSource.code == args.source))).scalar()
            if source_id is None:
                raise SystemExit(f"출처 없음: {args.source}")
        index = await ms.build_index(db)
        sig = await ms.lexicon_signature(db)
        built_at = time.monotonic()
        _log(event="start", lexicon=sig[0], batch=args.batch, source=args.source, loop=args.loop)
        while True:
            # 렉시콘이 바뀌었거나 오래됐으면 인덱스 재적재
            if totals["batches"] % 5 == 0 or time.monotonic() - built_at > s.LEXICON_REFRESH_S:
                new_sig = await ms.lexicon_signature(db)
                if new_sig != sig or time.monotonic() - built_at > s.LEXICON_REFRESH_S:
                    index = await ms.build_index(db)
                    sig, built_at = new_sig, time.monotonic()
                    _log(event="index_rebuilt", lexicon=sig[0])
            if ms.over_load():
                _log(event="load_wait", loadavg=round(os.getloadavg()[0], 1))
                await asyncio.sleep(20)
                continue
            rows = await ms.fetch_untagged(db, source_id=source_id, limit=args.batch)
            if not rows:
                if touched:
                    await ms.refresh_terms(db, touched)
                    _log(event="refresh", terms=len(touched))
                    touched.clear()
                await _save_state(db, {**totals, "idle": True})
                if not args.loop:
                    break
                await asyncio.sleep(args.idle)
                continue
            t0 = time.monotonic()
            try:
                res = await ms.tag_rows(db, index, rows, embed=not args.no_embed, fuzzy=args.fuzzy)
            except SQLAlchemyError as e:
                await db.rollback()
                _log(event="db_error", error=type(e).__name__, retry_in=5)
                await asyncio.sleep(5)
                continue
            dt = time.monotonic() - t0
            totals["rows"] += res.n_rows
            totals["with_terms"] += res.n_with_terms
            totals["embedded"] += res.n_embedded
            totals["batches"] += 1
            touched |= res.touched_terms
            _log(
                event="batch",
                rows=res.n_rows,
                with_terms=res.n_with_terms,
                embedded=res.n_embedded,
                sents_per_s=round(res.n_rows / dt) if dt > 0 else None,
                ms_spot=res.ms_spot,
                ms_embed=res.ms_embed,
                ms_db=res.ms_db,
                last_id=rows[-1].id,
                gb=res.gb,
                embed_blocked=res.embed_blocked,
                total=totals["rows"],
            )
            if res.embed_blocked:
                _log(
                    event="embed_blocked",
                    gb=res.gb,
                    cap_gb=s.CORPUS_MAX_GB,
                    note="용량 상한 — 임베딩 중단, 태깅은 계속",
                )
            if totals["batches"] % args.refresh_every == 0 and touched:
                try:
                    await ms.refresh_terms(db, touched)
                    _log(event="refresh", terms=len(touched))
                except SQLAlchemyError as e:
                    await db.rollback()
                    _log(event="refresh_error", error=type(e).__name__, terms=len(touched))
                touched.clear()
                await _save_state(db, totals)
            if args.max and totals["rows"] >= args.max:
                if touched:
                    await ms.refresh_terms(db, touched)
                    touched.clear()
                await _save_state(db, totals)
                break
    _log(event="done", **totals)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(130)
