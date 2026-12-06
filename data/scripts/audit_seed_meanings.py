"""시드 뜻 감사 — 조직 사전(seed·verified, 한국어) 뜻을 LLM이 '표현·조직 맥락에 맞는가' 판정해 implausible을 표시한다.

10주차 테스트 보고서 TC-INT-HAL-003(틀린 뜻 주입) 대응. 사전 히트는 런타임 검증이 없으므로(LLM 0회)
시드를 바꾼 뒤·배포 전에 이 스크립트를 돌린다. implausible 로 표시된 뜻은 조회·퀴즈에서 빠진다
(app/services/audit_service.py).

사용 (make audit-seed ARGS="..."):
  uv run python ../../data/scripts/audit_seed_meanings.py --dry-run            # 판정만 출력
  uv run python ../../data/scripts/audit_seed_meanings.py                      # 아직 안 본 뜻만 판정·표시
  uv run python ../../data/scripts/audit_seed_meanings.py --force --codes org_dev,org_sales
  uv run python ../../data/scripts/audit_seed_meanings.py --unflag             # implausible 표시 전부 해제
"""

from __future__ import annotations

import argparse
import asyncio
import json

import _bootstrap  # noqa: F401

from app.ai.llm import get_llm
from app.db import get_sessionmaker
from app.services import audit_service


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="", help="조직 코드 콤마 구분 (기본: org 축 전부)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--force", action="store_true", help="이미 판정한 뜻도 다시 본다")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--unflag", action="store_true")
    args = ap.parse_args()
    llm = get_llm()
    async with get_sessionmaker()() as db:
        if args.unflag:
            print(json.dumps({"unflagged": await audit_service.unflag(db)}, ensure_ascii=False))
            return 0
        if not llm.enabled:
            print("LLM이 꺼져 있어요 (LLM_PROVIDER·LLM_API_KEY)")
            return 2
        codes = [c.strip() for c in args.codes.split(",") if c.strip()] or None
        s = await audit_service.run(db, llm, codes=codes, limit=args.limit, force=args.force, dry_run=args.dry_run)
    print(
        json.dumps(
            {
                "checked": s.checked,
                "ok": s.ok,
                "flagged": s.flagged,
                "errors": s.errors,
                "unjudged": s.unjudged,
                "dry_run": args.dry_run,
                "llm": f"{llm.provider}:{llm.model}",
                "flagged_items": s.flagged_items,
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
