"""10주차 테스트 보고서 지적 반영 — D-01 저장 근거 검사 · D-02 졸업 시험 서버 잠금 · HAL-003 시드 뜻 감사.

LLM은 FakeLLM(감사 판정은 프롬프트의 뜻 문구로 흉내). 판정 품질 자체는 실제 LLM 실행(보고서 8.2절 HAL-003)으로 본다.
"""

import re

from sqlalchemy import text

from app.db import get_sessionmaker
from app.services import audit_service, quiz_service
from tests.helpers import set_groups, signup


async def _dev_user(client):
    u = await signup(client)
    await set_groups(client, u["headers"], my=("gen30", ["org_dev"]), target=(None, [], None))
    return u


# ---------- D-01: 사전·지식DB에 근거한 저장만 ----------


async def test_save_rejects_term_or_meaning_without_dictionary_or_knowledge_basis(client):
    u = await _dev_user(client)
    h = u["headers"]
    look = (await client.get("/api/lookup", params={"q": "스파이크"}, headers=h)).json()["data"]
    ok = {"term": look["term"], "meaning": look["mine"]["meaning"], "my_group": "org_dev"}
    assert (await client.post("/api/lookup/save", json=ok, headers=h)).json()["data"]["cards"] >= 1
    # 다른 조직의 뜻(비교 카드)도 사전 근거라 통과
    other = {"term": look["term"], "meaning": look["others"][0]["meaning"], "my_group": "org_dev"}
    assert (await client.post("/api/lookup/save", json=other, headers=h)).status_code == 200
    for bad in (
        {"term": "뀨랑뽀", "meaning": "지어낸 뜻", "my_group": "org_dev"},  # 사전·지식DB에 없는 표현
        {"term": look["term"], "meaning": "지어낸 뜻", "my_group": "org_dev"},  # 있는 표현 + 지어낸 뜻
    ):
        r = await client.post("/api/lookup/save", json=bad, headers=h)
        assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR", r.text


# ---------- D-02: 졸업 시험은 서버도 잠근다 ----------


async def test_exam_is_locked_until_ten_mastered_then_opens_with_ten_mixed_cards(client):
    u = await _dev_user(client)
    h = u["headers"]
    assert (await client.get("/api/learn/home", headers=h)).json()["data"]["exam_ready"] is False
    r = await client.post("/api/learn/session", json={"mode": "exam"}, headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "EXAM_LOCKED", r.text
    body = {"mode": "course", "course": "코드·리뷰", "size": 10}
    s = (await client.post("/api/learn/session", json=body, headers=h)).json()["data"]
    assert len(s["cards"]) == 10
    for c in s["cards"]:  # 두 번 연속 정답 → 익힘 10개 → 열림
        for _ in range(2):
            assert (
                await client.post(f"/api/cards/{c['id']}/review", json={"correct": True}, headers=h)
            ).status_code == 200
    home = (await client.get("/api/learn/home", headers=h)).json()["data"]
    assert home["mastered"] == 10 and home["exam_ready"] is True
    ex = (await client.post("/api/learn/session", json={"mode": "exam"}, headers=h)).json()["data"]
    assert ex["title"] == "졸업 시험" and len(ex["cards"]) == 10 and len({c["quiz"] for c in ex["cards"]}) >= 2
    assert len({c["term_id"] for c in ex["cards"]}) == 10


# ---------- HAL-003: 틀린 뜻 10개 주입 → 감사 → 조회·퀴즈에서 빠진다 ----------

WRONG = [f"주입한 틀린 뜻 {i}" for i in range(10)]
PICK_SQL = text(
    "SELECT s.id, t.surface, s.meaning FROM senses s JOIN slang_terms t ON t.id = s.term_id "
    "JOIN groups g ON g.id = s.group_id WHERE g.code = 'org_dev' AND t.status = 'seed' AND t.lang = 'ko' "
    "ORDER BY t.id LIMIT 10"
)


def _fake_auditor(name: str, prompt: str) -> dict:
    assert name == audit_service.NAME
    verdicts = []
    for line in prompt.splitlines():
        m = re.search(r"id=(\d+)", line)
        if m:
            bad = "주입한 틀린 뜻" in line
            verdicts.append({"id": int(m.group(1)), "verdict": "implausible" if bad else "ok", "reason": "테스트 판정"})
    return {"verdicts": verdicts}


async def _shown(client, h, rows) -> int:
    n = 0
    for (_, surf, _), w in zip(rows, WRONG, strict=True):
        d = (await client.get("/api/lookup", params={"q": surf, "my": ["org_dev"]}, headers=h)).json()["data"]
        n += (d.get("mine") or {}).get("meaning") == w
    return n


async def test_seed_audit_hides_injected_wrong_meanings_from_lookup_and_quiz(client, fake_llm):
    u = await _dev_user(client)
    h = u["headers"]
    async with get_sessionmaker()() as db:
        rows = (await db.execute(PICK_SQL)).all()
        for (sid, _, _), w in zip(rows, WRONG, strict=True):
            await db.execute(text("UPDATE senses SET meaning = :m, audit = '' WHERE id = :id"), {"m": w, "id": sid})
        await db.commit()
    try:
        assert await _shown(client, h, rows) == 10  # 감사 전: 사전은 그대로 보여 준다 (설계)
        fake_llm.responder = _fake_auditor
        async with get_sessionmaker()() as db:
            s = await audit_service.run(db, fake_llm, codes=["org_dev"], force=True)
            assert s.flagged == 10 and s.errors == 0 and s.checked >= 10
            assert {x["meaning"] for x in s.flagged_items} == set(WRONG)
            pool = await quiz_service.load_pool(db, ["org_dev"])
        assert await _shown(client, h, rows) == 0
        assert not any(r.meaning in WRONG for r in pool)  # 퀴즈 풀에서도 빠진다
        d = (await client.get("/api/lookup", params={"q": rows[0][1], "my": ["org_dev"]}, headers=h)).json()["data"]
        assert d["basis"] != "사전" or (d.get("mine") or {}).get("meaning") not in WRONG
    finally:  # 같은 DB를 쓰는 다른 테스트를 위해 원래 뜻·감사 상태로 되돌린다
        async with get_sessionmaker()() as db:
            for sid, _, orig in rows:
                await db.execute(
                    text("UPDATE senses SET meaning = :m, audit = '', audit_reason = '' WHERE id = :id"),
                    {"m": orig, "id": sid},
                )
            await db.commit()
