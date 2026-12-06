"""평가 v2 말뭉치 표본: 검증된 표현이 든 실제 문장 N개를 뽑아 eval_set_v2_corpus.jsonl 로.

gold_terms = 그 문장에서 탐지된 verified/seed 표현(탐지기와 같은 코드라 '탐지'가 아니라 번역 쪽 지표용),
src = 출처 사전확률 argmax 집단, tgt = 세대 축이면 반대쪽 세대(gen10·20 → gen50, gen40·50 → gen20),
조직은 org_dev↔org_sales.

사용 (apps/api에서): uv run python ../../data/scripts/make_eval2_sample.py [--n 150] [--seed 7]
"""

import argparse
import asyncio
import json
import random

import _bootstrap  # noqa: F401
from _bootstrap import DATA
from sqlalchemy import text as sql

from app.db import get_sessionmaker
from app.services import lexicon_service

REJECT = ["라는 뜻", "의미한다", "의미합니다", "신조어", "줄임말", "표현이다", "표현입니다"]
OPPOSITE = {"gen10": "gen50", "gen20": "gen50", "gen30": "gen50", "gen40": "gen20", "gen50": "gen20"}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    random.seed(args.seed)
    Session = get_sessionmaker()
    out = []
    async with Session() as db:
        idx = await lexicon_service.get_index(db, force=True)
        axis = {r["code"]: r["axis"] for r in (await db.execute(sql("SELECT code, axis FROM groups"))).mappings()}
        rows = (
            await db.execute(
                sql(
                    """
                    SELECT cs.text, s.group_priors
                    FROM corpus_sents cs JOIN corpus_sources s ON s.id = cs.source_id
                    WHERE cardinality(cs.term_ids) > 0 AND cs.quality >= 0.6 AND cs.n_chars BETWEEN 10 AND 80
                    ORDER BY random() LIMIT :k
                    """
                ),
                {"k": args.n * 8},
            )
        ).mappings()
        for r in rows:
            spans = [sp for sp in idx.spot(r["text"], fuzzy=False) if idx.entries[sp.term_id].verified]
            if not spans:
                continue
            gens = {g: float(v) for g, v in (r["group_priors"] or {}).items() if axis.get(g) == "gen"}
            if not gens:
                continue
            src = max(gens.items(), key=lambda kv: kv[1])[0]
            out.append(
                {
                    "id": len(out) + 1,
                    "text": r["text"],
                    "src": [src],
                    "tgt": [OPPOSITE.get(src, "gen50")],
                    "gold_terms": sorted({sp.surface for sp in spans}),
                    "meaning_keywords": [],
                    "reject_patterns": REJECT,
                }
            )
            if len(out) >= args.n:
                break
    p = DATA / "eval" / "eval_set_v2_corpus.jsonl"
    p.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out), encoding="utf-8")
    print(f"{len(out)} 문장 → {p}")


if __name__ == "__main__":
    asyncio.run(main())
