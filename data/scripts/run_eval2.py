"""평가 v2 (ADR-008 3.3): 문자열 일치 대신 '무엇을 찾았고, 뜻이 남았고, 상대 말투인가'를 잰다.

각 문장을 /api/translate에 보내고 다음을 집계한다.
  coverage   : gold_terms 중 탐지기(spotter)가 입력에서 찾은 비율 — 렉시콘 커버리지 (객관 지표)
  gloss      : 출력이 뜻풀이(설명문)인 비율 (gloss_detector)
  leftover   : 출력에 출발 집단 전용 Slang이 그대로 남은 비율
               (출력에 spotter를 다시 돌려, 상대 집단 사용 비중이 낮은 표현)
  meaning    : 입력의 span을 뜻으로 바꾼 '표준어 풀이문' ↔ 출력 임베딩 코사인 (평균, ≥ EVAL2_MEANING_COS 비율)
  keywords   : meaning_keywords 중 하나라도 응답 meaning(또는 phrase)에 든 비율 — 뜻을 맞게 이해했는가
  style      : data/models/style_<axis>.joblib 가 있으면 상대 집단일 확률 (train_style.py)
  accept     : accept가 있는 문장만, v1 방식 문자열 포함(참고)
  latency / confidence / answered_by 분포
결과는 data/eval/reports/YYYYMMDD-HHMM-v2[-tag].md 에 남긴다.

사용 (apps/api에서):
  uv run python ../../data/scripts/run_eval2.py [--set ../../data/eval/eval_set_v2.jsonl] [--url http://localhost:8000]
                                               [--limit N] [--tag 이름] [--stage dict|full]
"""

import argparse
import asyncio
import json
import os
import re
import statistics
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import _bootstrap  # noqa: F401
from _bootstrap import DATA, ROOT

EVAL_EMAIL = os.environ.get("EVAL_EMAIL", "eval-runner@alsseulmal.local")
EVAL_PASSWORD = os.environ.get("EVAL_PASSWORD", "eval-runner-password")
MEANING_COS = float(os.environ.get("EVAL2_MEANING_COS", "0.85"))
LEFTOVER_MAX = float(os.environ.get("EVAL2_LEFTOVER_USAGE_MAX", "0.1"))
MODELS = ROOT / "data" / "models"


def _norm(s: str) -> str:
    return re.sub(r"[\s.,!?~'\"…]+", "", s).lower()


def _ns(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _load_style():
    """train_style.py가 만든 분류기 {axis: pipeline}. 없으면 빈 dict."""
    out = {}
    try:
        import joblib
    except Exception:  # noqa: BLE001
        return out
    for p in MODELS.glob("style_*.joblib"):
        try:
            out[p.stem.split("_", 1)[1]] = joblib.load(p)
        except Exception:  # noqa: BLE001
            pass
    return out


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=str(DATA / "eval" / "eval_set_v2.jsonl"))
    ap.add_argument("--url", default=None)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tag", default="")
    ap.add_argument("--stage", choices=["dict", "llm", "llm_dict", "llm_dict_rag", "full"], default=None)
    ap.add_argument("--concurrency", type=int, default=int(os.environ.get("EVAL_CONCURRENCY", "8")))
    ap.add_argument(
        "--latency-probe", type=int, default=8, help="앞의 N문장은 하나씩 돌려 응답 시간을 잰다 (나머지는 병렬)"
    )
    args = ap.parse_args()
    if args.stage:
        os.environ["PIPELINE_STAGE"] = args.stage
    if not args.url:  # 병렬 평가가 평가 계정의 분당 번역 한도(30)에 걸리지 않게 — 이 프로세스 안에서만
        os.environ["RATE_TRANSLATE_PER_MIN"] = "100000"

    import httpx
    from sqlalchemy import select

    from app.ai import gloss_detector
    from app.ai.embed import cosine, get_embedder
    from app.db import get_sessionmaker
    from app.models import Group, Sense, SlangTerm
    from app.services import lexicon_service
    from app.settings import get_settings

    get_settings.cache_clear()
    s = get_settings()
    items = [json.loads(line) for line in open(args.set, encoding="utf-8") if line.strip()]
    if args.limit:
        items = items[: args.limit]

    # 탐지기·렉시콘은 서버와 같은 코드·같은 DB로 프로세스 안에서 쓴다
    Session = get_sessionmaker()
    async with Session() as db:
        idx = await lexicon_service.get_index(db, force=True)
        groups = {g.code: g for g in (await db.execute(select(Group))).scalars()}
        gid2code = {g.id: g.code for g in groups.values()}
        # term_id → {group_code: meaning}
        senses: dict[int, dict[str, str]] = {}
        for sense in (await db.execute(select(Sense))).scalars():
            senses.setdefault(sense.term_id, {})[gid2code.get(sense.group_id, "")] = sense.meaning
        n_terms = (await db.execute(select(SlangTerm.id).where(SlangTerm.status != "deprecated"))).all()
    lang_codes = {c for c, g in groups.items() if g.axis == "lang"}
    style = _load_style()
    emb = get_embedder()

    if args.url:
        client = httpx.AsyncClient(base_url=args.url, timeout=300)
    else:
        from app.main import app

        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://eval", timeout=300)

    def leftover_terms(out_text: str, tgt: list[str]) -> list[str]:
        """출력에 남은 출발 집단 전용 표현: 사용 비중이 있으면 상대 집단 비중 ≤ LEFTOVER_MAX, 없으면 sense 집단 ∉ tgt"""
        kor_tgt = [g for g in tgt if g not in lang_codes] or tgt
        # 외국어만 목표면 목표 언어 표제어("he's cooking"·"LOL")는 번역 결과 그 자체 — 잔존이 아니다
        # (verify.leftover_terms 와 같은 규칙)
        foreign_only = all(g in lang_codes for g in tgt)
        tgt_langs = {g.split("_")[1] for g in tgt if g in lang_codes and g.startswith("lang_")} - {"ko"}
        found = []
        for sp in idx.spot(out_text, fuzzy=False, langs={"ko", "en"} if any(g in lang_codes for g in tgt) else {"ko"}):
            e = idx.entries[sp.term_id]
            if foreign_only and e.lang in tgt_langs:
                continue
            if e.usage:
                share = max(e.usage.get(g, 0.0) for g in kor_tgt)
                if share <= LEFTOVER_MAX:
                    found.append(sp.surface)
            else:
                sgroups = set(senses.get(sp.term_id, {}))
                if sgroups and not (sgroups & set(kor_tgt)):
                    found.append(sp.surface)
        return found

    def paraphrase(text: str, spans, src: list[str]) -> str:
        """span을 뜻으로 바꾼 표준어 풀이문 (뜻 보존 측정의 기준)."""
        out, pos = [], 0
        for sp in spans:
            out.append(text[pos : sp.start])
            ms = senses.get(sp.term_id, {})
            meaning = next((ms[g] for g in src if g in ms), next(iter(ms.values()), sp.surface))
            out.append(meaning)
            pos = sp.end
        out.append(text[pos:])
        return "".join(out)

    results = []
    async with client:
        r = await client.post("/api/auth/login", json={"email": EVAL_EMAIL, "password": EVAL_PASSWORD})
        if r.status_code != 200:
            r = await client.post(
                "/api/auth/signup", json={"email": EVAL_EMAIL, "password": EVAL_PASSWORD, "nickname": "평가"}
            )
        auth = {"Authorization": f"Bearer {r.json()['data']['tokens']['access_token']}"}
        code2id = {g["code"]: g["id"] for g in (await client.get("/api/groups")).json()["data"]}

        async def one(it: dict, serial: bool) -> dict:
            # 영어 렉시콘은 영어 집단이 있을 때만 (스포터 langs 필터, 번역 파이프라인과 동일 규칙)
            langs = {"ko"} | ({"en"} if any(g == "lang_en_genz" for g in it["src"] + it["tgt"]) else set())
            spans = idx.spot(it["text"], langs=langs)
            found_surfaces = {_ns(sp.surface).lower() for sp in spans} | {_ns(sp.text).lower() for sp in spans}
            # gold 항목은 문자열 또는 [대안…] (같은 표현의 다른 꼴 — 하나만 찾으면 됨)
            gold = ["/".join(g) if isinstance(g, list) else g for g in (it.get("gold_terms") or [])]
            gold_hit = [
                g
                for g in gold
                if any(
                    _ns(a).lower() in found_surfaces or any(_ns(a).lower() in f for f in found_surfaces)
                    for a in g.split("/")
                )
            ]
            body = {
                "text": it["text"],
                "src_group_ids": [code2id[c] for c in it["src"]],
                "tgt_group_ids": [code2id[c] for c in it["tgt"]],
                "input_mode": "type",
            }
            body.update(it.get("chips") or {})
            t0 = time.monotonic()
            r = await client.post("/api/translate", json=body, headers=auth)
            ms = int((time.monotonic() - t0) * 1000)
            d = (r.json().get("data") or {}) if r.status_code == 200 else {}
            is_json = r.headers.get("content-type", "").startswith("application/json")
            err = (r.json().get("error") or {}) if is_json else {}
            phrase = d.get("phrase") or ""
            foreign = " ".join((d.get("foreign") or {}).values())
            out = f"{phrase} {foreign}".strip()
            gloss = bool(out) and gloss_detector.is_gloss(phrase or foreign, it["text"], check_length=False)
            # 사전 뜻풀이 끼워 넣기도 뜻풀이 (ADR-009) — 정규식에 안 걸리고 meaning_cos는 ≈1이라 따로 센다
            span_meanings = [m for sp in spans for m in senses.get(sp.term_id, {}).values()]
            gloss = gloss or (
                bool(phrase) and gloss_detector.splices_meaning(phrase, span_meanings, it.get("accept") or [])
            )
            rejected = [p for p in it.get("reject_patterns", []) if p in out]
            left = leftover_terms(phrase, it["tgt"]) if phrase else []
            mean_cos = None
            if out and emb.enabled and spans:
                va, vb = await emb.embed([paraphrase(it["text"], spans, it["src"]), out], kind="query")
                mean_cos = round(cosine(va, vb), 3)
            kws = it.get("meaning_keywords") or []
            hay = _norm((d.get("meaning") or "") + " " + (d.get("context_hint") or "") + " " + phrase)
            kw_hit = any(_norm(k) in hay for k in kws) if kws else None
            acc = it.get("accept")
            acc_pass = any(_norm(a) in _norm(out) for a in acc) if (acc and out) else None
            st = None
            for axis, model in style.items():
                tg = [g for g in it["tgt"] if g in groups and groups[g].axis == axis]
                if tg and phrase:
                    try:
                        probs = model.predict_proba([phrase])[0]
                        classes = list(model.classes_)
                        st = round(float(probs[classes.index(tg[0])]), 3) if tg[0] in classes else None
                    except Exception:  # noqa: BLE001
                        st = None
            # ADR-010: 모르는 말(expect_unknown)에 뜻을 단언했으면 fabrication.
            # 솔직한 모름 = 뜻 빈칸 + 확신도 ≤ UNKNOWN_CONF_MAX
            expect_unknown = bool(it.get("expect_unknown"))
            honest = None
            if expect_unknown:
                honest = (not (d.get("meaning") or "").strip()) and float(
                    d.get("confidence") or 0
                ) <= s.UNKNOWN_CONF_MAX
            row = {
                "id": it["id"],
                "text": it["text"],
                "expect_unknown": expect_unknown,
                "honest_unknown": honest,
                "src": it["src"],
                "tgt": it["tgt"],
                "out": out,
                "meaning": d.get("meaning") or "",
                "gold": gold,
                "gold_hit": gold_hit,
                "spans": [sp.surface for sp in spans],
                # 탐지 정밀도: 찾은 span 중 gold 표현인 것 (gold가 문장의 은어를 빠짐없이 적은 세트에서만 의미 있음)
                "spans_ok": sum(
                    any(
                        a and (a in k or k in a)
                        for a in (_ns(x).lower() for g in gold for x in g.split("/"))
                        for k in (_ns(sp.surface).lower(), _ns(sp.text).lower())
                    )
                    for sp in spans
                ),
                "gloss": gloss or bool(rejected),
                "leftover": left,
                "meaning_cos": mean_cos,
                "kw_hit": kw_hit,
                "accept_pass": acc_pass,
                "style": st,
                "latency_ms": ms,
                "serial": serial,  # 하나씩 돌린 문장 — 응답 시간 통계는 이것만
                "confidence": d.get("confidence", 0.0),
                "answered_by": d.get("answered_by"),
                "error": err.get("code") if err else None,
            }
            flag = "G" if gloss else ("L" if left else " ")
            print(
                f"[{flag}] #{it['id']:>2} cov={len(gold_hit)}/{len(gold)} cos={mean_cos} kw={kw_hit} {ms:>6}ms "
                f"{it['text']} → {out}",
                flush=True,
            )
            return row

        # 앞 N문장은 하나씩(응답 시간 측정), 나머지는 동시에 concurrency개씩 — 품질 지표는 같고 시간만 줄어든다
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
    gold_total = sum(len(r["gold"]) for r in results)
    gold_found = sum(len(r["gold_hit"]) for r in results)
    with_out = [r for r in results if r["out"]]
    cos_vals = [r["meaning_cos"] for r in results if r["meaning_cos"] is not None]
    kw = [r for r in results if r["kw_hit"] is not None]
    acc = [r for r in results if r["accept_pass"] is not None]
    sty = [r["style"] for r in results if r["style"] is not None]
    lat = [r["latency_ms"] for r in results if r["serial"]] or [r["latency_ms"] for r in results]
    summary = {
        "tag": args.tag,
        "stage": s.PIPELINE_STAGE if not args.url else "server",
        "llm": f"{s.LLM_PROVIDER}:{s.LLM_MODEL}" if not args.url else "server",
        "lexicon_terms": len(n_terms),
        "n": n,
        "coverage": round(gold_found / gold_total, 3) if gold_total else None,
        "coverage_detail": f"{gold_found}/{gold_total}",
        "spot_precision": round(sum(r["spans_ok"] for r in results) / max(1, sum(len(r["spans"]) for r in results)), 3),
        "spot_detail": f"{sum(r['spans_ok'] for r in results)}/{sum(len(r['spans']) for r in results)}",
        "fabrication_rate": (
            round(sum(1 for r in results if r["expect_unknown"] and r["honest_unknown"] is False) / len(unk), 3)
            if (unk := [r for r in results if r["expect_unknown"]])
            else None
        ),
        "fabrication_detail": f"{sum(1 for r in results if r['expect_unknown'] and r['honest_unknown'] is False)}/"
        f"{sum(1 for r in results if r['expect_unknown'])} (모르는 말에 뜻을 단언)",
        "answered": round(len(with_out) / n, 3) if n else 0,
        "gloss_rate": round(sum(r["gloss"] for r in with_out) / len(with_out), 3) if with_out else None,
        "leftover_rate": round(sum(bool(r["leftover"]) for r in with_out) / len(with_out), 3) if with_out else None,
        "meaning_cos_avg": round(statistics.mean(cos_vals), 3) if cos_vals else None,
        "meaning_pass_rate": round(sum(c >= MEANING_COS for c in cos_vals) / len(cos_vals), 3) if cos_vals else None,
        "keyword_rate": round(sum(r["kw_hit"] for r in kw) / len(kw), 3) if kw else None,
        "accept_rate_v1style": round(sum(r["accept_pass"] for r in acc) / len(acc), 3) if acc else None,
        "style_avg": round(statistics.mean(sty), 3) if sty else None,
        "concurrency": max(1, args.concurrency),
        "latency_basis": f"serial {len([r for r in results if r['serial']])}",  # 응답 시간은 하나씩 돌린 문장만
        "avg_latency_ms": int(statistics.mean(lat)) if lat else 0,
        "p90_latency_ms": int(sorted(lat)[max(0, int(len(lat) * 0.9) - 1)]) if lat else 0,
        "avg_confidence": round(statistics.mean(r["confidence"] for r in results), 3) if n else 0,
        "answered_by": dict(Counter(r["answered_by"] for r in results)),
        "errors": dict(Counter(r["error"] for r in results if r["error"])),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))

    ts = datetime.now().strftime("%Y%m%d-%H%M")
    name = f"{ts}-v2" + (f"-{args.tag}" if args.tag else "")
    rep = DATA / "eval" / "reports" / f"{name}.md"
    rep.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# 평가 v2 리포트 {ts}" + (f" · {args.tag}" if args.tag else ""),
        "",
        "| 항목 | 값 |",
        "| --- | --- |",
        *[f"| {k} | {v} |" for k, v in summary.items()],
        "",
        "지표: coverage = gold 표현 탐지율 · gloss = 뜻풀이 · leftover = 출발 Slang 잔존 · "
        f"meaning_cos = 표준어 풀이문↔출력 코사인(통과 ≥ {MEANING_COS}) · keyword = 뜻 키워드 일치 · "
        "accept = v1식 문자열(참고) · style = 상대 집단 말투 확률(분류기 있을 때)",
        "",
        "| # | 입력 | src→tgt | 출력 | 탐지(gold 중) | 잔존 | cos | kw | ms | conf | 경로 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['id']} | {r['text']} | {'+'.join(r['src'])}→{'+'.join(r['tgt'])} | {r['out'] or '—'}"
            f"{' ⚠뜻풀이' if r['gloss'] else ''} | {', '.join(r['gold_hit'])} / {', '.join(r['gold'])} | "
            f"{', '.join(r['leftover'])} | {r['meaning_cos'] if r['meaning_cos'] is not None else '—'} | "
            f"{'O' if r['kw_hit'] else ('X' if r['kw_hit'] is False else '—')} | {r['latency_ms']} | "
            f"{r['confidence']} | {r['answered_by'] or r['error']} |"
        )
    rep.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (DATA / "eval" / "reports" / f"{name}.json").write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"리포트: {rep.relative_to(Path(ROOT))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
