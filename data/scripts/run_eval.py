"""평가 20문장 자동 채점 (명세 8.3).

각 문장을 /api/translate에 보내고
  (a) phrase(+foreign)가 accept 문자열을 포함하거나, accept와 임베딩 코사인 최대 ≥ 0.8 → 통과
  (b) reject_patterns에 걸리면 실패
출력: 통과율, 실패 문장과 출력, 평균 latency, 평균 confidence, gloss_regenerated 비율.
결과는 data/eval/reports/YYYYMMDD-HHMM[-stage].md 로 남긴다.

e5 같은 로컬 임베딩은 서로 무관한 문장끼리도 코사인이 0.7~0.85로 높게 나와 (b) 기준이 느슨해진다.
그래서 '문자열 포함 통과'와 '임베딩 통과'를 따로 집계하고, 임베딩 기준선(무관한 문장쌍 코사인)도 함께 적는다.

사용 (apps/api에서):
  uv run python ../../data/scripts/run_eval.py               # 앱을 프로세스 안(ASGI)에서 띄워 호출
  uv run python ../../data/scripts/run_eval.py --stage dict  # 단계별 (dict|llm|llm_dict|llm_dict_rag|full)
  uv run python ../../data/scripts/run_eval.py --url http://localhost:8000  # 떠 있는 서버로
"""

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime

import _bootstrap  # noqa: F401
from _bootstrap import DATA

EMB_PASS = float(os.environ.get("EVAL_EMB_PASS", "0.8"))  # API 임베딩 0.8 (명세), e5는 .env에서 0.93
EVAL_EMAIL = os.environ.get("EVAL_EMAIL", "eval-runner@alsseulmal.local")
EVAL_PASSWORD = os.environ.get("EVAL_PASSWORD", "eval-runner-password")
BASELINE_PAIRS = [
    ("오늘 점심 뭐 먹지", "배포 일정이 미뤄졌어요"),
    ("물이 제대로 올랐네", "결제가 안 되고 있어요"),
    ("he's cooking", "회의실 예약했어요"),
    ("마음만 받을게", "지표가 확 올랐네요"),
]


def _norm(s: str) -> str:
    return re.sub(r"[\s.,!?~'\"]+", "", s).lower()


# 한국어 종결어미만 다른 경우('물이 올랐네' ≈ '물이 올랐구먼')를 같은 말로 본다.
# accept의 마지막 음절이 흔한 어미면 떼고 비교. 엄격(그대로 포함)과 별도로 집계한다.
_ENDINGS = set("네다어요지야군나라죠음임게걸데")


def _stem(a: str) -> str:
    n = _norm(a)
    if len(n) >= 4 and n[-1] in _ENDINGS:
        n = n[:-1]
    return n


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["dict", "llm", "llm_dict", "llm_dict_rag", "full"], default=None)
    ap.add_argument("--url", default=None, help="이미 떠 있는 API 주소. 없으면 프로세스 안에서 앱을 띄운다")
    ap.add_argument("--set", default=str(DATA / "eval" / "eval_set_v1.jsonl"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--concurrency", type=int, default=int(os.environ.get("EVAL_CONCURRENCY", "8")))
    ap.add_argument(
        "--latency-probe", type=int, default=8, help="앞의 N문장은 하나씩 돌려 응답 시간을 잰다 (나머지는 병렬)"
    )
    args = ap.parse_args()
    if not args.url:  # 병렬 평가가 평가 계정의 분당 번역 한도(30)에 걸리지 않게 — 이 프로세스 안에서만
        os.environ["RATE_TRANSLATE_PER_MIN"] = "100000"

    if args.stage:
        if args.url:
            print("--stage는 프로세스 안 실행에서만 쓸 수 있어요 (서버 설정 PIPELINE_STAGE)")
            return 2
        os.environ["PIPELINE_STAGE"] = args.stage

    import httpx

    from app.ai.embed import cosine, get_embedder
    from app.settings import get_settings

    get_settings.cache_clear()
    s = get_settings()
    stage = s.PIPELINE_STAGE if not args.url else "server"

    if args.url:
        client = httpx.AsyncClient(base_url=args.url, timeout=300)
    else:
        from app.main import app

        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://eval", timeout=300)

    items = [json.loads(line) for line in open(args.set, encoding="utf-8") if line.strip()]
    if args.limit:
        items = items[: args.limit]

    emb = get_embedder()
    baseline: list[float] = []
    if emb.enabled:
        for a, b in BASELINE_PAIRS:
            va, vb = await emb.embed([a, b], kind="query")
            baseline.append(cosine(va, vb))

    results = []
    async with client:
        # 평가 전용 계정으로 로그인 (없으면 가입) — 본 개발 계약: Bearer 토큰 + 집단 id
        r = await client.post("/api/auth/login", json={"email": EVAL_EMAIL, "password": EVAL_PASSWORD})
        if r.status_code != 200:
            r = await client.post(
                "/api/auth/signup", json={"email": EVAL_EMAIL, "password": EVAL_PASSWORD, "nickname": "평가"}
            )
        auth = {"Authorization": f"Bearer {r.json()['data']['tokens']['access_token']}"}
        code2id = {g["code"]: g["id"] for g in (await client.get("/api/groups")).json()["data"]}

        async def one(it: dict, serial: bool) -> dict:
            t0 = time.monotonic()
            r = await client.post(
                "/api/translate",
                json={
                    "text": it["text"],
                    "src_group_ids": [code2id[c] for c in it["src"]],
                    "tgt_group_ids": [code2id[c] for c in it["tgt"]],
                    "input_mode": "type",
                },
                headers=auth,
            )
            ms = int((time.monotonic() - t0) * 1000)
            body = r.json()
            d = body.get("data") or {}
            err = body.get("error")
            phrase = d.get("phrase") or ""
            foreign = " ".join((d.get("foreign") or {}).values())
            out = f"{phrase} {foreign}".strip()
            rejected = [p for p in it.get("reject_patterns", []) if p in out]
            strict_pass = any(_norm(a) in _norm(out) for a in it["accept"]) if out else False
            str_pass = strict_pass or (any(_stem(a) in _norm(out) for a in it["accept"]) if out else False)
            best = 0.0
            if out and emb.enabled:
                vecs = await emb.embed([out] + it["accept"], kind="query")
                best = max(cosine(vecs[0], v) for v in vecs[1:])
            emb_pass = best >= EMB_PASS
            ok = bool(out) and not rejected and (str_pass or emb_pass)
            row = {
                "id": it["id"],
                "text": it["text"],
                "src": it["src"],
                "tgt": it["tgt"],
                "out": out,
                "ok": ok,
                "str_pass": str_pass,
                "strict_pass": strict_pass,
                "emb_pass": emb_pass,
                "best_cos": round(best, 3),
                "rejected": rejected,
                "latency_ms": ms,
                "serial": serial,  # 하나씩 돌린 문장 — 응답 시간 통계는 이것만
                "confidence": d.get("confidence", 0.0),
                "gloss_regenerated": bool(d.get("gloss_regenerated")),
                "answered_by": d.get("answered_by"),
                "error": err.get("code") if err else None,
            }
            mark = "PASS" if ok else "FAIL"
            print(f"[{mark}] #{it['id']:>2} {ms:>6}ms cos={best:.2f} {it['text']} → {out}", flush=True)
            return row

        # 앞 N문장은 하나씩(응답 시간 측정), 나머지는 동시에 concurrency개씩 — 통과율은 같고 시간만 줄어든다
        conc = max(1, args.concurrency)
        probe = items if conc == 1 else items[: max(0, args.latency_probe)]
        for it in probe:
            results.append(await one(it, True))
        sem = asyncio.Semaphore(conc)

        max_load = float(os.environ.get("EVAL_MAX_LOAD", "0.8")) * (os.cpu_count() or 1)

        async def guarded(it: dict) -> dict:
            async with sem:
                # 서버 자원은 80%까지만 — 부하(1분 평균)가 CPU 수 × 0.8을 넘으면 새 문장을 잠깐 미룬다
                while os.getloadavg()[0] > max_load:
                    await asyncio.sleep(1)
                return await one(it, False)

        results += await asyncio.gather(*(guarded(it) for it in items[len(probe) :]))

    n = len(results)
    passed = sum(r["ok"] for r in results)
    str_only = sum(r["ok"] and r["str_pass"] for r in results)
    strict_only = sum(r["ok"] and r["strict_pass"] for r in results)
    lat = [r["latency_ms"] for r in results if r["serial"]] or [r["latency_ms"] for r in results]
    summary = {
        "stage": stage,
        "llm": f"{s.LLM_PROVIDER}:{s.LLM_MODEL}" if not args.url else "server",
        "embed": f"{s.EMBED_PROVIDER}:{s.EMBED_MODEL}",
        "n": n,
        "pass_rate": round(passed / n, 3) if n else 0,
        "emb_pass_threshold": EMB_PASS,
        "pass_rate_string_only": round(str_only / n, 3) if n else 0,
        "pass_rate_strict_string": round(strict_only / n, 3) if n else 0,
        "concurrency": max(1, args.concurrency),
        "latency_basis": f"serial {len([r for r in results if r['serial']])}",  # 응답 시간은 하나씩 돌린 문장만
        "avg_latency_ms": int(statistics.mean(lat)) if lat else 0,
        "p90_latency_ms": int(sorted(lat)[max(0, int(len(lat) * 0.9) - 1)]) if lat else 0,
        "avg_confidence": round(statistics.mean(r["confidence"] for r in results), 3) if n else 0,
        "gloss_regenerated_rate": round(sum(r["gloss_regenerated"] for r in results) / n, 3) if n else 0,
        "errors": sum(1 for r in results if r["error"]),
        "embed_baseline_unrelated_cos": round(statistics.mean(baseline), 3) if baseline else None,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))

    ts = datetime.now().strftime("%Y%m%d-%H%M")
    rep = DATA / "eval" / "reports" / f"{ts}-{stage}.md"
    rep.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# 평가 리포트 {ts} · stage={stage}",
        "",
        "| 항목 | 값 |",
        "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in summary.items()],
        "",
        f"통과 기준: accept 문자열 포함(종결어미 1음절 차이 허용) 또는 임베딩 코사인 ≥ {EMB_PASS}, reject 패턴 없음. "
        f"임베딩 기준선(무관한 문장쌍 평균 코사인) = {summary['embed_baseline_unrelated_cos']} — "
        "기준선이 0.8에 가까우면 임베딩 통과는 믿기 어렵고 '문자열만' 통과율을 본다.",
        "",
        "| # | 입력 | src→tgt | 출력 | 결과 | 문자열 | cos | ms | conf | 경로 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['id']} | {r['text']} | {','.join(r['src'])}→{','.join(r['tgt'])} | {r['out'] or '(없음)'} | "
            f"{'통과' if r['ok'] else '실패'} | {'O' if r['str_pass'] else ''} | {r['best_cos']} | {r['latency_ms']} | "
            f"{r['confidence']} | {r['answered_by']}{' ' + r['error'] if r['error'] else ''} |"
        )
    fails = [r for r in results if not r["ok"]]
    if fails:
        lines += ["", "## 실패 문장", ""]
        lines += [f"- #{r['id']} {r['text']} → `{r['out'] or '(없음)'}` {r['rejected'] or ''}" for r in fails]
    rep.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"report: {rep}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
