"""LLM 후보 생성 (개발명세서 7.4). 시드를 few-shot으로 집단별 후보를 만들어 ai_candidate로 저장.

- confidence = LLM 값 × 0.5, status=ai_candidate, source=ai → 사전 화면에 나오지 않고 번역 프롬프트에 '미검증'으로만.
- verified로 올리는 것은 사람만 (/admin/verify, 같은 집단 2명 일치).
- 금칙어 목록에 걸리거나 뜻풀이 패턴이 든 등가 표현은 버린다.
사용: (apps/api에서) uv run python ../../data/scripts/gen_candidates.py --group gen20 --n 20 [--dry-run]
"""

import argparse
import asyncio
import json
import random

import _bootstrap  # noqa: F401
from sqlalchemy import func, select

from app.ai.gloss_detector import GLOSS_PATTERNS
from app.ai.llm import LLMError, get_llm
from app.ai.prompts import render
from app.db import get_sessionmaker
from app.models import Equivalent, Example, Group, Sense, SlangTerm
from app.services.textnorm import nospace

BLOCKLIST = {"틀딱", "급식충", "한남", "김치녀", "맘충", "꼰대충"}  # 비하 표현 (7.8) — 목록 관리


async def _five_shot(db, group: Group) -> list[dict]:
    rows = (
        await db.execute(
            select(SlangTerm, Sense)
            .join(Sense, Sense.term_id == SlangTerm.id)
            .where(Sense.group_id == group.id, SlangTerm.status.in_(("seed", "verified")))
        )
    ).all()
    out = []
    for t, s in random.sample(rows, min(5, len(rows))):
        eqs = (
            await db.execute(
                select(Equivalent.phrase, Group.code)
                .join(Group, Group.id == Equivalent.target_group_id)
                .where(Equivalent.sense_id == s.id)
            )
        ).all()
        exs = (await db.execute(select(Example.text, Example.situation).where(Example.sense_id == s.id))).all()
        eqd: dict[str, list[str]] = {}
        for p, c in eqs:
            eqd.setdefault(c, []).append(p)
        out.append(
            {
                "surface": t.surface,
                "meaning": s.meaning,
                "register": s.register,
                "polarity": s.polarity,
                "equivalents": eqd,
                "examples": [{"text": x, "situation": y} for x, y in exs],
            }
        )
    return out


def _clean(item: dict, existing: set[str]) -> dict | None:
    surface = " ".join(str(item.get("surface", "")).split())
    if not (2 <= len(surface) <= 30) or nospace(surface) in existing or any(b in surface for b in BLOCKLIST):
        return None
    eqs = {
        k: [
            p
            for p in (v if isinstance(v, list) else [v])
            if isinstance(p, str) and not any(g.search(p) for g in GLOSS_PATTERNS)
        ]
        for k, v in (item.get("equivalents") or {}).items()
    }
    eqs = {k: v for k, v in eqs.items() if v}
    if len(eqs) < 1 or not item.get("meaning"):
        return None
    try:
        conf = max(0.0, min(1.0, float(item.get("confidence", 0.3))))
    except (TypeError, ValueError):
        conf = 0.3
    return {**item, "surface": surface, "equivalents": eqs, "confidence": round(conf * 0.5, 2)}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", required=True)
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--targets", default="gen20,gen50,org_dev,lang_en_genz")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    llm = get_llm()
    if not llm.enabled:
        raise SystemExit("LLM이 설정되지 않았어요 (LLM_PROVIDER / LLM_API_KEY)")
    async with get_sessionmaker()() as db:
        groups = {g.code: g for g in (await db.execute(select(Group))).scalars()}
        group = groups[args.group]
        targets = [t for t in args.targets.split(",") if t in groups and t != group.code]
        existing = {nospace(s) for (s,) in (await db.execute(select(SlangTerm.surface))).all()}
        prompt = render(
            "gen_candidates",
            group_label=group.label,
            group_code=group.code,
            n=args.n,
            existing=json.dumps(sorted(existing)[:200], ensure_ascii=False),
            target_groups=", ".join(targets),
            five_shot_examples=json.dumps(await _five_shot(db, group), ensure_ascii=False),
        )
        try:
            raw = await llm.complete_json(prompt, name="gen_candidates", timeout=600, temperature=0.8, max_tokens=2000)
        except LLMError as e:
            raise SystemExit(f"LLM 실패: {e}") from e
        proposed = [i for i in raw.get("items") or [] if isinstance(i, dict)]
        items = [c for c in (_clean(i, existing) for i in proposed) if c]
        print(json.dumps({"proposed": len(proposed), "kept": len(items)}, ensure_ascii=False))
        if args.dry_run and len(items) < len(proposed):
            for i in proposed:
                if not _clean(i, existing):
                    print("  버림:", json.dumps(i, ensure_ascii=False)[:300])
        for it in items[:20]:
            print(" -", it["surface"], "·", it["meaning"], it["equivalents"])
        if args.dry_run:
            return
        for it in items:
            t = SlangTerm(surface=it["surface"], variants=[], status="ai_candidate", source="ai")
            s = Sense(
                group_id=group.id,
                meaning=str(it["meaning"])[:200],
                register=str(it.get("register") or "중립")[:16],
                polarity=int(it.get("polarity") or 0),
                confidence=it["confidence"],
            )
            for code, phrases in it["equivalents"].items():
                if code in groups:
                    for p in phrases[:2]:
                        s.equivalents.append(Equivalent(target_group_id=groups[code].id, phrase=p[:200]))
            for ex in (it.get("examples") or [])[:2]:
                if isinstance(ex, dict) and ex.get("text"):
                    s.examples.append(
                        Example(text=str(ex["text"])[:200], situation=str(ex.get("situation") or "")[:60], source="ai")
                    )
            t.senses.append(s)
            db.add(t)
        await db.commit()
        n = (
            await db.execute(select(func.count()).select_from(SlangTerm).where(SlangTerm.status == "ai_candidate"))
        ).scalar()
        print(f"saved {len(items)} candidates (total ai_candidate={n})")


if __name__ == "__main__":
    asyncio.run(main())
