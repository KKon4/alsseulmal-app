"""MVP2 지표 요약 (ADR-015, docs/pivot-w11/01-analysis.md M-1~M-8) — events 테이블을 읽어 표로 찍는다.

  make metrics                # 최근 30일
  make metrics ARGS="--days 7 --json"
같은 값을 팀 계정으로 GET /api/admin/metrics 에서도 볼 수 있다.
"""

from __future__ import annotations

import argparse
import asyncio
import json

import _bootstrap  # noqa: F401

LABELS = {
    "alert_response": "M-1 알림 반응률 (알림 액션 ÷ 띄운 알림)",
    "badge_7d_return": "M-2 배지를 본 사용자의 7일 재방문",
    "doc_to_pass": "M-3 서류 점검 → 점검 패스 관심 (사용자 기준)",
    "quote_view_per_doc": "M-4 원문 대조 열람 (문서 1건당)",
    "o1_to_doc": "M-8 용어 모듈(O1) → 문서 점검 전환 (기준 3%)",
    "llm_krw_per_active_user": "M-8 활성 사용자 1인당 이번 달 LLM 비용(원, 기준 100원)",
}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    from app.db import get_engine, get_sessionmaker
    from app.services import event_service

    async with get_sessionmaker()() as db:
        m = await event_service.metrics(db, args.days)
    await get_engine().dispose()
    if args.json:
        print(m.model_dump_json(indent=1))
        return 0
    print(f"# MVP2 지표 — 최근 {m.days}일 ({m.since:%Y-%m-%d} 이후)\n")
    print("사용자:", json.dumps(m.users, ensure_ascii=False))
    print("\n| 지표 | 값 |\n|---|---|")
    for key, label in LABELS.items():
        v = m.rates.get(key)
        shown = "—(자료 없음)" if v is None else (f"{v:.1f}" if key.startswith("llm") else f"{v:.1%}")
        print(f"| {label} | {shown} |")
    print("\n| 이벤트 | 수 |\n|---|---|")
    for k, v in m.funnel.items():
        print(f"| {k} | {v} |")
    print()
    for n in m.notes:
        print("-", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
