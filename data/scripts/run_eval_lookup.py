"""단어 조회(AI 조사 경로) 평가 — 사전에 없는 회사말 N개를 /api/lookup 에 넣고 뜻이 accept 키워드를 담는지 채점한다.

10주차 테스트 보고서 TC-NF-QLT-002 대응: 번역 평가(run_eval.py)는 Drop 된 기능이라 새 플로우의 LLM 품질을 재지 못했다.
이 세트는 조직 사전(seed·verified)에 없는 표현만 골라 사전 히트가 아닌 AI 조사(지식DB) 품질을 본다.
채점: basis가 '모름'이 아니고, 뜻(공백 제거)에 accept 중 하나가 들어 있고, reject 패턴이 없으면 통과. 게이트 70%.
결과: data/eval/reports/YYYYMMDD-HHMM-lookup.md / .json

사용 (make eval-lookup ARGS="..."):
  uv run python ../../data/scripts/run_eval_lookup.py
  uv run python ../../data/scripts/run_eval_lookup.py --url http://localhost:8000 --fresh
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import time
from datetime import datetime
from pathlib import Path

import _bootstrap  # noqa: F401

DATA = Path(__file__).resolve().parents[1]
_WS = re.compile(r"\s+")


def nospace(s: str) -> str:
    return _WS.sub("", s or "")


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=str(DATA / "eval" / "eval_set_lookup_v1.jsonl"))
    ap.add_argument("--url", default=None, help="이미 떠 있는 API 주소. 없으면 프로세스 안에서 앱을 띄운다")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--gate", type=float, default=0.7)
    ap.add_argument("--fresh", action="store_true", help="지식DB 캐시를 지우고 새로 조사한다 (프로세스 안 실행만)")
    args = ap.parse_args()
    if not args.url:
        os.environ["RATE_TRANSLATE_PER_MIN"] = "100000"  # 체험 토큰 분당 제한(30)에 걸리지 않게 — 이 프로세스 안에서만

    import httpx

    from app.settings import get_settings

    get_settings.cache_clear()
    items = [json.loads(line) for line in open(args.set, encoding="utf-8") if line.strip()]
    if args.limit:
        items = items[: args.limit]

    if args.url:
        client = httpx.AsyncClient(base_url=args.url, timeout=300)
    else:
        from app.main import app

        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://eval", timeout=300)
        if args.fresh:
            from sqlalchemy import delete

            from app.db import get_sessionmaker
            from app.models import LlmKnowledge
            from app.services.knowledge_service import key_of

            async with get_sessionmaker()() as db:
                await db.execute(delete(LlmKnowledge).where(LlmKnowledge.key.in_([key_of(it["q"]) for it in items])))
                await db.commit()

    headers = {"X-Trial-Token": f"tc-eval-lookup-{int(time.time())}"}
    results = []
    async with client:
        for it in items:
            t0 = time.monotonic()
            r = await client.get(
                "/api/lookup", params={"q": it["q"], "my": it.get("my", []), "bg": it.get("bg", [])}, headers=headers
            )
            ms = int((time.monotonic() - t0) * 1000)
            d = (r.json().get("data") or {}) if r.status_code == 200 else {}
            meaning = d.get("meaning") or ""
            hay = nospace(meaning + " " + (d.get("hint") or ""))
            hit = next((a for a in it["accept"] if nospace(a) in nospace(meaning)), None)
            rejected = any(p in meaning for p in it.get("reject_patterns", []))
            ok = r.status_code == 200 and d.get("basis") != "모름" and hit is not None and not rejected
            results.append(
                {
                    "id": it["id"],
                    "q": it["q"],
                    "status": r.status_code,
                    "basis": d.get("basis"),
                    "confidence": d.get("confidence"),
                    "sources": len(d.get("sources") or []),
                    "ms": ms,
                    "meaning": meaning,
                    "hit": hit,
                    "rejected": rejected,
                    "pass": ok,
                }
            )
            tag = "PASS" if ok else "FAIL"
            print(f"{tag} #{it['id']} {it['q']!r} basis={d.get('basis')} {ms}ms hit={hit!r} | {meaning[:70]}")
            _ = hay
    n = len(results)
    passed = sum(1 for x in results if x["pass"])
    lat = [x["ms"] for x in results]
    basis = {}
    for x in results:
        basis[x["basis"] or "오류"] = basis.get(x["basis"] or "오류", 0) + 1
    summary = {
        "set": Path(args.set).name,
        "n": n,
        "pass": passed,
        "pass_rate": round(passed / n, 3) if n else 0,
        "gate": args.gate,
        "gate_met": (passed / n >= args.gate) if n else False,
        "basis": basis,
        "avg_latency_ms": int(statistics.mean(lat)) if lat else 0,
        "p90_latency_ms": sorted(lat)[max(0, int(round(0.9 * n + 0.5)) - 1)] if lat else 0,
        "errors": sum(1 for x in results if x["status"] != 200),
        "fresh": args.fresh,
        "url": args.url or "in-process",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    ts = datetime.now().strftime("%Y%m%d-%H%M")
    rep = DATA / "eval" / "reports" / f"{ts}-lookup.md"
    lines = [f"# 조회 평가 리포트 {ts} · AI 조사 경로", "", "| 항목 | 값 |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in summary.items()]
    lines += [
        "",
        "| # | 표현 | basis | 확신도 | 출처 | ms | 통과 | 뜻 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for x in results:
        lines.append(
            f"| {x['id']} | {x['q']} | {x['basis']} | {x['confidence']} | {x['sources']} | {x['ms']} | "
            f"{'O' if x['pass'] else 'X'} | {x['meaning'].replace('|', '/')[:90]} |"
        )
    rep.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rep.with_suffix(".json").write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"report: {rep}")
    return 0 if summary["gate_met"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
