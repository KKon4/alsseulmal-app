"""말투 분류기 (평가 v2 'style' 지표).

말뭉치 문장을 출처의 집단 사전확률(argmax)로 라벨링해 글자 n-gram 로지스틱 회귀를 학습.

라벨은 '이 출처 사용자의 대다수 집단'이라는 가정이므로 근사치다(ADR-008 5장).
평가에서 상대 집단 말투 확률을 보는 용도로만 쓴다.
축(axis)별로 하나씩: style_gen.joblib, style_org.joblib. 사전확률 최대값이 MIN_PRIOR 미만인 출처는 제외.

사용 (apps/api에서): uv run python ../../data/scripts/train_style.py [--per-source 40000] [--axis gen]
"""

import argparse
import asyncio
import json
import random

import _bootstrap  # noqa: F401
from _bootstrap import ROOT
from sqlalchemy import text as sql

from app.db import get_sessionmaker

MODELS = ROOT / "data" / "models"
MIN_PRIOR = 0.4


async def _load(axis: str, per_source: int) -> tuple[list[str], list[str]]:
    Session = get_sessionmaker()
    xs: list[str] = []
    ys: list[str] = []
    async with Session() as db:
        srcs = (await db.execute(sql("SELECT id, code, group_priors FROM corpus_sources"))).mappings().all()
        axis_groups = {
            r["code"]: r["axis"] for r in (await db.execute(sql("SELECT code, axis FROM groups"))).mappings()
        }
        for src in srcs:
            priors = {g: float(v) for g, v in (src["group_priors"] or {}).items() if axis_groups.get(g) == axis}
            if not priors:
                continue
            top, p = max(priors.items(), key=lambda kv: kv[1])
            if p < MIN_PRIOR:
                continue
            rows = (
                await db.execute(
                    sql(
                        "SELECT text FROM corpus_sents WHERE source_id = :sid AND quality >= 0.5 "
                        "ORDER BY random() LIMIT :n"
                    ),
                    {"sid": src["id"], "n": per_source},
                )
            ).scalars()
            texts = list(rows)
            xs.extend(texts)
            ys.extend([top] * len(texts))
            print(json.dumps({"source": src["code"], "label": top, "n": len(texts)}, ensure_ascii=False))
    return xs, ys


def train(xs: list[str], ys: list[str]):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import make_pipeline

    pipe = make_pipeline(
        TfidfVectorizer(analyzer="char_wb", ngram_range=(1, 3), min_df=3, max_features=300_000, sublinear_tf=True),
        LogisticRegression(max_iter=300, C=2.0, class_weight="balanced"),
    )
    xtr, xte, ytr, yte = train_test_split(xs, ys, test_size=0.1, random_state=7, stratify=ys)
    pipe.fit(xtr, ytr)
    return pipe, pipe.score(xte, yte)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-source", type=int, default=40_000)
    ap.add_argument("--axis", choices=["gen", "org", "all"], default="all")
    args = ap.parse_args()
    import joblib

    MODELS.mkdir(parents=True, exist_ok=True)
    for axis in ["gen", "org"] if args.axis == "all" else [args.axis]:
        xs, ys = await _load(axis, args.per_source)
        labels = sorted(set(ys))
        if len(labels) < 2 or len(xs) < 2000:
            print(f"[{axis}] 라벨 {labels} / 문장 {len(xs)} — 학습하기엔 부족, 건너뜀")
            continue
        random.seed(7)
        pipe, acc = train(xs, ys)
        joblib.dump(pipe, MODELS / f"style_{axis}.joblib")
        info = {"axis": axis, "labels": labels, "n": len(xs), "holdout_acc": round(acc, 3)}
        print(json.dumps(info, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
