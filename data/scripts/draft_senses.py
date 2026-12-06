"""후보 → LLM 초안 (ADR-008 3.2-3, 채굴 ③). 프롬프트 app/ai/prompts/draft_sense.md.

status='new' 후보를 점수 내림차순으로 MINE_DRAFT_BATCH 개씩 집어 LLM(app/ai/llm.py)에 묻고
term_candidates.draft 에 저장 → 'drafted' | 'rejected'(is_slang false·멸칭).
후보마다 커밋하므로 중간에 죽어도 이어서 돈다.
Ollama 는 요청을 직렬화하므로 동시성 1. JSON 라인 로그에 시간·토큰을 남긴다.

사용: (apps/api에서) uv run python ../../data/scripts/draft_senses.py [--limit 1500] [--min-score 0] [--status new]
      [--timeout 180] [--max-errors 20]
"""

import argparse
import asyncio
import json
import logging
import sys
import time

import _bootstrap  # noqa: F401
from sqlalchemy import select

from app.ai.llm import get_llm
from app.db import get_sessionmaker
from app.models import Group, TermCandidate
from app.services import mining_service as ms
from app.settings import get_settings


def _log(**kw: object) -> None:
    print(json.dumps({"ts": int(time.time()), **kw}, ensure_ascii=False), flush=True)


async def main() -> None:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=1500)
    ap.add_argument("--min-score", type=float, default=0.0)
    ap.add_argument("--status", default="new")
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--max-errors", type=int, default=20, help="연속 LLM 오류가 이만큼이면 종료")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # mining_service 의 후보별 JSON 라인(시간·토큰)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    llm = get_llm()
    if not llm.enabled:
        raise SystemExit("LLM이 설정되지 않았어요 (LLM_PROVIDER / LLM_API_KEY)")
    done = {"drafted": 0, "rejected": 0, "error": 0}
    t_start = time.monotonic()
    errors_in_row = 0
    async with get_sessionmaker()() as db:
        groups = [c for (c,) in (await db.execute(select(Group.code))).all()]
        _log(event="start", limit=args.limit, min_score=args.min_score, status=args.status, model=llm.model)
        while sum(done.values()) < args.limit:
            batch = list(
                (
                    await db.execute(
                        select(TermCandidate)
                        .where(TermCandidate.status == args.status, TermCandidate.score >= args.min_score)
                        .order_by(TermCandidate.score.desc(), TermCandidate.id)
                        .limit(min(s.MINE_DRAFT_BATCH, args.limit - sum(done.values())))
                    )
                ).scalars()
            )
            if not batch:
                break
            for c in batch:
                r = await ms.draft_candidate(db, llm, c, groups, timeout=args.timeout)
                done[r] += 1
                if r == "error":
                    errors_in_row += 1
                    # 같은 후보를 다시 집지 않게 점수를 살짝 낮춰 뒤로 보낸다 (status 는 그대로 → 다음 실행에서 재시도)
                    c.score = float(c.score) - 0.01
                    await db.commit()
                    if errors_in_row >= 5:
                        await asyncio.sleep(30)
                    if errors_in_row >= args.max_errors:
                        _log(event="abort", reason="too many LLM errors", **done)
                        sys.exit(2)
                else:
                    errors_in_row = 0
                elapsed = time.monotonic() - t_start
                n = sum(done.values())
                if n % 10 == 0:
                    _log(event="progress", **done, per_hour=round(n / elapsed * 3600) if elapsed > 0 else None)
    elapsed = time.monotonic() - t_start
    _log(
        event="done",
        **done,
        minutes=round(elapsed / 60, 1),
        per_hour=round(sum(done.values()) / elapsed * 3600) if elapsed > 0 else None,
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(130)
