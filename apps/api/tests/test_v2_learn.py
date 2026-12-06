"""S6·S7 저장 → 작업 → 카드, 오늘의 카드(시드 채움), 복습 SM-2, 연속일, 사전 상세, 내 저장."""

from app.ai.llm import LLMTimeout
from tests.helpers import gid, signup

GOOD = {
    "phrase": "오늘 물이 제대로 올랐네",
    "meaning": "실력이 최고조",
    "mood": "감탄",
    "register": "칭찬",
    "foreign": {},
    "context_hint": "",
    "used_terms": [],
    "key_terms": ["뚝딱퇴근템"],
}


async def _translate(client, u, text="오늘도 뚝딱퇴근템 성공"):
    body = {"text": text, "src_group_ids": [await gid(client, "gen20")], "tgt_group_ids": [await gid(client, "gen50")]}
    return (await client.post("/api/translate", json=body, headers=u["headers"])).json()["data"]


async def test_save_job_cards_today_review(client, fake_llm):
    u = await signup(client)
    fake_llm.responder = lambda n, p: GOOD if n == "translate" else LLMTimeout("x")  # 카드는 템플릿 경로
    d = await _translate(client, u)
    r = await client.post(f"/api/translate/{d['id']}/save", headers=u["headers"])
    assert r.status_code == 202
    job_id = r.json()["data"]["job_id"]
    job = (await client.get(f"/api/jobs/{job_id}", headers=u["headers"])).json()["data"]
    assert job["status"] == "done" and len(job["result"]["cards"]) == 2
    today = (await client.get("/api/cards/today", headers=u["headers"])).json()["data"]
    assert len(today["cards"]) == 5 and today["done"] == 0 and today["streak"] == 0
    fronts = [c["front"] for c in today["cards"]]
    assert "뚝딱퇴근템" in fronts and "찢었다" in fronts  # 내 카드 + 시드로 채움
    card = next(c for c in today["cards"] if c["front"] == "뚝딱퇴근템")
    ok = next(o for o in card["options"])
    r = (await client.post(f"/api/cards/{card['id']}/review", json={"correct": True}, headers=u["headers"])).json()[
        "data"
    ]
    assert r["score_delta"] == 10 and r["done"] == 1 and r["streak"] == 1
    # 정답 카드는 내일 이후로 → 오늘 목록에서 빠짐
    today2 = (await client.get("/api/cards/today", headers=u["headers"])).json()["data"]
    assert card["id"] not in [c["id"] for c in today2["cards"]]
    # 오답은 1일 뒤 (다음 날 재출현)
    other = today2["cards"][0]
    r = (await client.post(f"/api/cards/{other['id']}/review", json={"correct": False}, headers=u["headers"])).json()[
        "data"
    ]
    assert r["score_delta"] == 0
    assert ok is not None


async def test_jobs_and_cards_are_private(client, fake_llm):
    u, other = await signup(client), await signup(client)
    fake_llm.responder = lambda n, p: GOOD if n == "translate" else LLMTimeout("x")
    d = await _translate(client, u)
    job_id = (await client.post(f"/api/translate/{d['id']}/save", headers=u["headers"])).json()["data"]["job_id"]
    assert (await client.get(f"/api/jobs/{job_id}", headers=other["headers"])).status_code == 404
    assert (await client.post(f"/api/translate/{d['id']}/save", headers=other["headers"])).status_code == 404
    today = (await client.get("/api/cards/today", headers=u["headers"])).json()["data"]
    r = await client.post(
        f"/api/cards/{today['cards'][0]['id']}/review", json={"correct": True}, headers=other["headers"]
    )
    assert r.status_code == 404


async def test_dict_my_saved_and_detail(client, fake_llm):
    u, other = await signup(client), await signup(client)
    fake_llm.responder = lambda n, p: GOOD if n == "translate" else LLMTimeout("x")
    d = await _translate(client, u, "오늘도 뚝딱퇴근템 성공 ㅋㅋ")
    await client.post(f"/api/translate/{d['id']}/save", headers=u["headers"])
    mine = (await client.get("/api/dict", params={"q": "뚝딱"}, headers=u["headers"])).json()["data"]
    assert mine and mine[0]["status"] == "ai_candidate"
    assert (await client.get("/api/dict", params={"q": "뚝딱"}, headers=other["headers"])).json()["data"] == []
    # 상세: 시드 '스파이크 치다' — 조직별 sense 2개 이상
    spike = (await client.get("/api/dict", params={"q": "스파이크"}, headers=u["headers"])).json()["data"][0]
    det = (await client.get(f"/api/dict/{spike['term_id']}", headers=u["headers"])).json()["data"]
    assert {s["group"] for s in det["senses"]} >= {"org_dev", "org_sales"}
    assert all(s["examples"] for s in det["senses"]) and any(s["equivalents"] for s in det["senses"])
    # 남의 후보 상세는 404
    cand_id = mine[0]["term_id"]
    assert (await client.get(f"/api/dict/{cand_id}", headers=other["headers"])).status_code == 404
