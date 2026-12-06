"""문서 점검 평가 — '범용 AI 요약'과 견준 위험 발견률·기한 재현·결정적 디테일 보존 (MVP2 검증 항목 M-6, ADR-015).

가상 문서 N건에 대해
  (1) 알쓸말 파이프라인: 규칙만 (LLM 0회) / 규칙 + AI 단계
  (2) 범용 요약: 같은 LLM에 "쉽게 설명하고 주의할 점과 기한을 알려 줘"라고만 물은 답
을 같은 기준으로 채점한다.
  · 위험 발견률   gold 위험을 짚었는가 — 파이프라인은 규칙 코드로, 범용 요약은 그 위험을 말하면 나올 낱말(any)로 (범용 쪽에 후한 기준)
  · 기한 재현율   gold 기한의 날짜를 맞혔는가 — 원문 날짜는 정확히, 계산한 날짜는 ±tol일
  · 디테일 보존   쉼표·'및/또는'·'미만/이하'·금액이 든 원문 조각이 답에 그대로 있는가
  · 출처 제시     기한마다 '어디서 온 날짜인지'(원문 발췌·확인 필요)를 밝혔는가 — 범용 요약은 원문 인용이 있으면 인정
한계: 문서와 gold를 규칙을 만든 사람이 썼다(낙관적). 실제 서류·전문가 gold로 다시 재야 한다 — 결과 해석은 docs/pivot-w11/03-result.md.

사용 (make eval-docs ARGS="..."):
  uv run python ../../data/scripts/run_eval_docs.py              # 규칙 + AI 단계 + 범용 요약 (LLM 필요)
  uv run python ../../data/scripts/run_eval_docs.py --no-llm     # 규칙만 (CI 게이트: 위험 0.9 · 기한 0.9)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import _bootstrap  # noqa: F401

DATA = Path(__file__).resolve().parents[1]
BASELINE_PROMPT = """아래 서류를 쉽게 설명해 주고, 주의해야 할 점과 기한(언제까지 무엇을 해야 하는지)을 알려 주세요.
JSON 하나로만 답하세요: {{"answer": "<설명 전체>"}}

[서류]
{document}
"""


def date_forms(d: date) -> list[str]:
    """답에 날짜가 있는지 볼 때 쓰는 표기들."""
    return [
        f"{d.year}. {d.month}. {d.day}",
        f"{d.year}.{d.month}.{d.day}",
        f"{d.year}-{d.month:02d}-{d.day:02d}",
        f"{d.month}월 {d.day}일",
        f"{d.month}월{d.day}일",
        f"{d.month}/{d.day}",
        f"{d.month}. {d.day}.",
    ]


def expected_due(g: dict, today: date) -> date:
    from app.docs import deadlines as dl

    if g.get("rule") == "next_month_15":
        return dl.next_month_15(today + timedelta(days=int(g["base"])))
    return today + timedelta(days=int(g["offset"]))


def nospace(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def score_text(answer: str, item: dict, today: date) -> dict:
    """자유 서술 답(범용 요약)을 gold 로 채점."""
    flat = nospace(answer)
    risks = [g for g in item["risks"] if not g.get("optional")]
    hit_r = sum(1 for g in risks if any(nospace(k) in flat for k in g["any"]))
    hit_d = 0
    for g in item["deadlines"]:
        want = expected_due(g, today)
        tol = int(g.get("tol", 0)) if g["kind"] != "sourced" else 0
        days = [want + timedelta(days=k) for k in range(-tol, tol + 1)]
        if any(nospace(f) in flat for d in days for f in date_forms(d)):
            hit_d += 1
    hit_k = sum(1 for k in item["details"] if nospace(k) in flat)
    return {
        "risk": hit_r,
        "risk_n": len(risks),
        "dl": hit_d,
        "dl_n": len(item["deadlines"]),
        "detail": hit_k,
        "detail_n": len(item["details"]),
    }


def score_analysis(a, item: dict, today: date) -> dict:
    """파이프라인 결과(Analysis)를 gold 로 채점."""
    codes = {f.code for f in a.findings}
    risks = [g for g in item["risks"] if not g.get("optional")]
    hit_r = sum(1 for g in risks if g["code"] in codes)
    hit_d = sourced_ok = 0
    for g in item["deadlines"]:
        want = expected_due(g, today)
        tol = int(g.get("tol", 0)) if g["kind"] != "sourced" else 0
        found = [d for d in a.deadlines if abs((d.due - want).days) <= tol and any(k in d.title for k in g["kw"])]
        if found:
            hit_d += 1
            d = found[0]
            # 출처 제시: 원문 날짜면 발췌가 있고, 아니면 '확인 필요'(derived/computed)로 표시됐는가
            if (g["kind"] == "sourced" and d.provenance == "sourced" and d.quote) or (
                g["kind"] != "sourced" and d.provenance in ("derived", "computed")
            ):
                sourced_ok += 1
    # 화면에 원문 그대로 보이는 조각: 위험 신호·기한의 발췌, 한눈에 보기의 사실 값, 처리 장소
    shown = nospace(
        " ".join(
            [f.quote for f in a.findings] + [d.quote + " " + d.place for d in a.deadlines] + [f.value for f in a.facts]
        )
    )
    hit_k = sum(1 for k in item["details"] if nospace(k) in shown)
    gold_codes = {g["code"] for g in item["risks"]}
    extra = [
        f.code for f in a.findings if f.severity in ("high", "mid") and f.origin == "rule" and f.code not in gold_codes
    ]
    return {
        "risk": hit_r,
        "risk_n": len(risks),
        "dl": hit_d,
        "dl_n": len(item["deadlines"]),
        "detail": hit_k,
        "detail_n": len(item["details"]),
        "prov": sourced_ok,
        "extra": extra,
        "ai": sum(1 for f in a.findings if f.origin == "ai"),
    }


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b:.0%})" if b else "—"


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=str(DATA / "eval" / "eval_set_docs_v1.jsonl"))
    ap.add_argument("--no-llm", action="store_true", help="규칙 단계만 채점 (LLM 호출 없음, CI용)")
    ap.add_argument("--gate", type=float, default=0.9, help="규칙 단계의 위험 발견률·기한 재현율 하한")
    ap.add_argument("--concurrency", type=int, default=4)
    args = ap.parse_args()

    from app.ai.llm import LLMError, get_llm
    from app.docs import engine, samples
    from app.docs import llm as docs_llm
    from app.docs import text as T
    from app.services import deadline_service
    from app.settings import get_settings

    today = deadline_service.today_kst()
    items = [json.loads(line) for line in open(args.set, encoding="utf-8") if line.strip()]
    for it in items:
        tpl = samples.BY_CODE[it["sample"]].template if it.get("sample") else it["text"]
        it["doc"] = samples.render(tpl, today)
    llm = get_llm()
    use_llm = not args.no_llm and llm.enabled
    sem = asyncio.Semaphore(args.concurrency)
    s = get_settings()

    async def one(it: dict) -> dict:
        row: dict = {"id": it["id"]}
        rules_only = engine.analyze(it["doc"], today=today)
        row["type"] = rules_only.doc_type
        row["rules"] = score_analysis(rules_only, it, today)
        if use_llm:
            async with sem:
                t0 = time.monotonic()
                full, note = await docs_llm.review(llm, engine.analyze(it["doc"], today=today), today=today)
                row["full_ms"] = int((time.monotonic() - t0) * 1000)
                row["full"] = score_analysis(full, it, today)
                row["full"]["rejected"] = note.rejected
                row["full"]["used"] = note.used
                t0 = time.monotonic()
                try:
                    out = await llm.complete_json(
                        BASELINE_PROMPT.format(document=T.mask_pii(T.normalize(it["doc"]))),
                        name="eval_generic_summary",
                        timeout=s.DOC_LLM_TIMEOUT_S,
                        temperature=0.2,
                        max_tokens=1500,
                    )
                    answer = str(out.get("answer") or json.dumps(out, ensure_ascii=False))
                except LLMError as e:
                    answer = ""
                    row["generic_error"] = type(e).__name__
                row["generic_ms"] = int((time.monotonic() - t0) * 1000)
                row["generic"] = score_text(answer, it, today)
                # 범용 요약이 원문 문장을 그대로 인용했는가 (출처 제시) — 기한 gold 의 원문 문장 기준
                quoted = 0
                for g in it["deadlines"]:
                    if g["kind"] != "sourced":
                        continue
                    want = expected_due(g, today)
                    segs = [
                        sg.text
                        for sg in T.segments(T.normalize(it["doc"]))
                        if any(f in sg.text for f in date_forms(want)[:2])
                    ]
                    if any(nospace(sg)[:18] in nospace(answer) for sg in segs):
                        quoted += 1
                row["generic"]["prov"] = quoted
                row["generic_answer"] = answer[:1200]
        return row

    rows = await asyncio.gather(*(one(it) for it in items))

    def total(key: str, a: str, b: str) -> tuple[int, int]:
        return sum(r[key][a] for r in rows if key in r), sum(r[key][b] for r in rows if key in r)

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    out_dir = DATA / "eval" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    n_sourced = sum(1 for it in items for g in it["deadlines"] if g["kind"] == "sourced")
    n_dl = sum(len(it["deadlines"]) for it in items)
    lines = [
        f"# 문서 점검 평가 (docs v1) — {stamp}",
        "",
        f"- 세트: `{Path(args.set).name}` {len(items)}건 (가상 문서) · 기준일 {today.isoformat()} · LLM: {llm.provider}/{llm.model if use_llm else '사용 안 함'}",
        '- 범용 요약 = 같은 LLM에 "쉽게 설명하고 주의할 점과 기한을 알려 줘"라고만 물은 답. 위험은 낱말이 나오면 인정(범용 쪽에 후한 기준).',
        "- 한계: 문서와 gold를 규칙을 만든 사람이 썼다. 실제 서류·전문가 gold로 다시 재야 한다.",
        "",
        "| 지표 | 알쓸말 (규칙만, LLM 0회) | 알쓸말 (규칙 + AI 단계) | 범용 AI 요약 |",
        "|---|---|---|---|",
    ]
    cols = ["rules", "full", "generic"]

    def cell(key: str, a: str, b: str) -> str:
        return pct(*total(key, a, b)) if any(key in r for r in rows) else "—"

    lines.append("| 위험 발견률 | " + " | ".join(cell(c, "risk", "risk_n") for c in cols) + " |")
    lines.append("| 기한 재현율 (날짜 일치) | " + " | ".join(cell(c, "dl", "dl_n") for c in cols) + " |")
    lines.append(
        "| 결정적 디테일 보존 (원문 그대로) | " + " | ".join(cell(c, "detail", "detail_n") for c in cols) + " |"
    )
    prov = []
    for c in cols:
        if not any(c in r for r in rows):
            prov.append("—")
        elif c == "generic":
            prov.append(pct(sum(r[c]["prov"] for r in rows), n_sourced) + " ¹")
        else:
            prov.append(pct(sum(r[c]["prov"] for r in rows), n_dl))
    lines.append("| 기한의 출처 제시 | " + " | ".join(prov) + " |")
    extra = sum(len(r["rules"]["extra"]) for r in rows)
    lines += [
        "",
        "¹ 범용 요약은 '원문 날짜' 기한에 대해 그 문장을 그대로 인용했는지만 본다(계산한 날짜에 '확인 필요'를 붙이는 개념이 없다).",
        "",
        f"- gold 밖의 높음·주의 신호(규칙): {extra}건 — 오탐 후보"
        + (
            f" · AI 추가 발견 {sum(r['full']['ai'] for r in rows if 'full' in r)}건, AI 단계에서 원문과 맞지 않아 버린 항목 {sum(r['full']['rejected'] for r in rows if 'full' in r)}건"
            if use_llm
            else ""
        ),
    ]
    if use_llm:
        ms_f = sorted(r["full_ms"] for r in rows)
        ms_g = sorted(r["generic_ms"] for r in rows)
        lines.append(
            f"- 지연(중앙값): AI 단계 {ms_f[len(ms_f) // 2] / 1000:.1f}s · 범용 요약 {ms_g[len(ms_g) // 2] / 1000:.1f}s · 규칙 단계는 0.1초 미만"
        )
    lines += [
        "",
        "## 문서별",
        "",
        "| 문서 | 유형 | 위험 (규칙 / +AI / 범용) | 기한 (규칙 / +AI / 범용) | 디테일 (규칙 / 범용) | gold 밖 신호 |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        f, g = r.get("full"), r.get("generic")
        lines.append(
            f"| {r['id']} | {r['type']} | {r['rules']['risk']}/{r['rules']['risk_n']} · {f['risk'] if f else '—'} · {g['risk'] if g else '—'} "
            f"| {r['rules']['dl']}/{r['rules']['dl_n']} · {f['dl'] if f else '—'} · {g['dl'] if g else '—'} "
            f"| {r['rules']['detail']}/{r['rules']['detail_n']} · {g['detail'] if g else '—'} | {', '.join(r['rules']['extra']) or '-'} |"
        )
    report = "\n".join(lines) + "\n"
    name = "docs" if use_llm else "docs-rules"
    (out_dir / f"{stamp}-{name}.md").write_text(report, encoding="utf-8")
    (out_dir / f"{stamp}-{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    if use_llm:
        (out_dir / "docs_v1.md").write_text(report, encoding="utf-8")
    print(report)
    r_hit, r_n = total("rules", "risk", "risk_n")
    d_hit, d_n = total("rules", "dl", "dl_n")
    ok = r_hit / r_n >= args.gate and d_hit / d_n >= args.gate
    print(
        f"gate({args.gate:.0%}) 규칙 단계: 위험 {r_hit / r_n:.0%} · 기한 {d_hit / d_n:.0%} → {'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
