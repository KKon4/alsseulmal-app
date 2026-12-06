"""시드 CSV → DB (명세 4장, 8.2). upsert라 여러 번 돌려도 된다.

한 행 = 표현 × 집단 → slang_terms 1 + senses 1 + equivalents n + examples 2, 그리고 예문 임베딩.
같은 surface의 여러 행은 한 term에 sense 여러 개('같은 말, 다른 뜻').
ADR-012: group 'org_*'는 모든 조직(org 축)에 같은 뜻으로 펼친다. 열 nuance(어감)·topic(코스 주제)은 선택.
사용: (apps/api에서) uv run python ../../data/scripts/seed_db.py [--no-embed]
"""

import asyncio
import csv
import json
import sys
import time

import _bootstrap  # noqa: F401
from _bootstrap import DATA
from scripts_common import embed_missing, embed_terms_missing
from sqlalchemy import delete, select

from app.db import get_sessionmaker
from app.models import Card, Equivalent, Example, Group, LevelEvent, Sense, Setting, SlangTerm, User
from app.services.level_service import DEFAULTS as LEVEL_DEFAULTS

EQ_PREFIX = "eq_"


def _split(v: str) -> list[str]:
    return [x.strip() for x in (v or "").split("|") if x.strip()]


async def seed(with_embed: bool = True) -> dict[str, int]:
    t0 = time.time()
    Session = get_sessionmaker()
    async with Session() as db:
        # 1) 집단
        groups: dict[str, Group] = {g.code: g for g in (await db.execute(select(Group))).scalars()}
        with open(DATA / "seed" / "groups.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                g = groups.get(r["code"])
                if g is None:
                    g = groups[r["code"]] = Group(code=r["code"])
                    db.add(g)
                g.axis, g.label, g.style, g.sort = r["axis"], r["label"], r["style"], int(r.get("sort") or 0)
        await db.flush()

        # 2) 표현·뜻·등가 표현·예문
        terms: dict[str, SlangTerm] = {t.surface: t for t in (await db.execute(select(SlangTerm))).scalars()}
        n_rows = 0
        with open(DATA / "seed" / "slang_seed.csv", encoding="utf-8") as f:
            raw_rows = list(csv.DictReader(f))
        # ADR-012: group 'org_*' = 모든 조직에 같은 뜻. 같은 표현의 조직 전용 행이 있으면 그 조직은 전용 행이 이긴다
        explicit = {(" ".join(r["surface"].split()), r["group"]) for r in raw_rows}
        org_codes = [c for c, g in groups.items() if g.axis == "org"]
        expanded: list[dict[str, str]] = []
        for r in raw_rows:
            if r["group"] == "org_*":
                surface = " ".join(r["surface"].split())
                for code in org_codes:
                    if (surface, code) not in explicit:
                        expanded.append({**r, "group": code})
            else:
                expanded.append(r)
        for r in expanded:
            n_rows += 1
            surface = " ".join(r["surface"].split())
            grp = groups[r["group"]]
            t = terms.get(surface)
            # 외국어 집단 시드(rizz·slay·he's cooking)는 그 언어 —
            # 영어 탐지 규칙(langs 필터·잔존 판정)이 맞게 (ADR-009)
            lang = r["group"].split("_")[1] if grp.axis == "lang" and r["group"].startswith("lang_") else "ko"
            if t is None:
                t = terms[surface] = SlangTerm(surface=surface, variants=[], status="seed", source="seed", lang=lang)
                db.add(t)
                await db.flush()
            elif lang != "ko" and t.lang == "ko" and t.source == "seed":
                t.lang = lang
            elif t.status == "ai_candidate":  # 사용자 저장으로 먼저 들어온 후보를 시드가 덮으면 시드로 승격
                t.status, t.source = "seed", "seed"
            t.variants = sorted(set(t.variants or []) | set(_split(r["variants"])))
            sense = (
                await db.execute(select(Sense).where(Sense.term_id == t.id, Sense.group_id == grp.id))
            ).scalar_one_or_none()
            if sense is None:
                sense = Sense(term_id=t.id, group_id=grp.id, meaning="")
                db.add(sense)
                await db.flush()
            sense.meaning = r["meaning"].strip()
            sense.register = r["register"].strip() or "중립"
            sense.polarity = int(r["polarity"] or 0)
            sense.confidence = 0.9
            # ADR-012: 어감·코스 주제 (열이 비면 기존 값 유지 — 감사·조사로 채운 nuance를 지우지 않는다)
            if (r.get("nuance") or "").strip():
                sense.nuance = r["nuance"].strip()
            if (r.get("topic") or "").strip():
                sense.topic = r["topic"].strip()
            # 등가 표현: 통째로 교체 (자기 집단을 향한 등가 표현은 뜻이 없으니 건너뛴다)
            await db.execute(delete(Equivalent).where(Equivalent.sense_id == sense.id))
            for col, val in r.items():
                if col.startswith(EQ_PREFIX) and val and val.strip():
                    code = col[len(EQ_PREFIX) :]
                    if code in groups and code != grp.code:
                        for p in _split(val):
                            db.add(Equivalent(sense_id=sense.id, target_group_id=groups[code].id, phrase=p))
            # 예문: 같은 문장은 임베딩을 살리고, 바뀐 것만 교체
            want = [
                (r["example1"].strip(), r["situation1"].strip()),
                (r["example2"].strip(), r["situation2"].strip()),
            ]
            want = [(x, s) for x, s in want if x]
            have = list((await db.execute(select(Example).where(Example.sense_id == sense.id))).scalars())
            keep_texts = {x for x, _ in want}
            for ex in have:
                if ex.text not in keep_texts:
                    await db.delete(ex)
            have_texts = {ex.text: ex for ex in have}
            for x, s in want:
                if x in have_texts:
                    have_texts[x].situation = s
                else:
                    db.add(Example(sense_id=sense.id, text=x, situation=s))
        await db.flush()

        # 3) 시드 학습 카드 (device_id NULL) — 저장 카드가 5장 미만일 때 채움
        with open(DATA / "seed" / "seed_cards.json", encoding="utf-8") as f:
            seed_cards = json.load(f)
        existing = {c.front: c for c in (await db.execute(select(Card).where(Card.device_id.is_(None)))).scalars()}
        for c in seed_cards:
            card = existing.get(c["front"]) or Card(device_id=None, front=c["front"], kind=c["kind"])
            card.kind, card.meaning, card.question = c["kind"], c["meaning"], c["question"]
            card.options, card.explanation = c["options"], c["explanation"]
            card.src_group_id = groups[c["src"]].id if c.get("src") in groups else None
            card.tgt_group_id = groups[c["tgt"]].id if c.get("tgt") in groups else None
            db.add(card)
        await db.commit()

        # 4) 정책 값 (ER-7: 코드가 아니라 설정 테이블) — 이미 있으면 건드리지 않는다
        for k, v in LEVEL_DEFAULTS.items():
            if await db.get(Setting, k) is None:
                db.add(Setting(key=k, value=v))
        # 5) 콜드 스타트 답변자: 팀 계정 3개 (6.5-2). 로그인 불가(비밀번호 없음), 모든 세대·조직 Lv1
        for i in range(1, 4):
            nick = f"알쓸말 팀 {i}"
            u = (
                await db.execute(select(User).where(User.nickname == nick, User.is_team.is_(True)))
            ).scalar_one_or_none()
            if u is None:
                u = User(nickname=nick, email=None, password_hash=None, is_team=True, my_groups=[], target_groups=[])
                db.add(u)
                await db.flush()
                for g in groups.values():
                    if g.axis in ("gen", "org"):
                        db.add(LevelEvent(user_id=u.id, group_id=g.id, delta=0, reason="certified"))
        await db.commit()

        n_emb = await embed_missing(db) if with_embed else 0
        n_term_emb = await embed_terms_missing(db) if with_embed else 0
        counts = {
            "rows": n_rows,
            "groups": len(groups),
            "terms": len(terms),
            "embedded": n_emb,
            "term_embedded": n_term_emb,
            "seconds": round(time.time() - t0, 1),
        }
    print(json.dumps(counts, ensure_ascii=False))
    return counts


if __name__ == "__main__":
    asyncio.run(seed(with_embed="--no-embed" not in sys.argv))
