"""ADR-011: 단어 조회(GET /lookup) · 카드 저장(POST /lookup/save) · 상대 집단 선택 완화(PUT /me/groups).

핵심 플로우: 모르는 말 → 우리 조직에서의 뜻 + 다른 데서는 → 카드 저장 → 퀴즈. 사전 히트는 LLM 호출 0회.
"""

import hashlib

from sqlalchemy import select

from app.db import get_sessionmaker
from app.models import CorpusDoc, CorpusSent, CorpusSource, LlmKnowledge, Sense, SlangTerm
from app.settings import get_settings
from tests.helpers import signup
from tests.test_grounded import RESEARCHED


async def test_dictionary_hit_shows_mine_others_and_team_phrases(client, fake_llm):
    r = await client.get("/api/lookup", params={"q": "나중에", "my": ["org_dev"], "bg": ["gen20"]})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["term"] == "나중에" and d["basis"] == "사전" and d["confidence"] >= 0.9
    assert d["mine"]["group"] == "org_dev" and d["mine"]["label"] == "개발팀" and "백로그" in d["mine"]["meaning"]
    assert d["others"][0]["group"] == "gen20" and "안 하겠다" in d["others"][0]["meaning"]  # 다른 데서는 (bg 우선)
    assert "백로그에 넣어 둘게요" in d["team_phrases"]  # 퀴즈 '우리 팀 말로는?' 정답 재료
    assert d["meaning"] == d["mine"]["meaning"] and d["examples"]
    assert fake_llm.prompts == []  # 사전 경로는 LLM 호출 없음


async def test_mine_follows_my_order_not_candidate_order(client):
    """'나중에'는 gen20 sense가 먼저지만 my=[org_dev, gen20]이면 조직 sense가 '우리 조직 뜻' (E2E에서 잡힌 버그)."""
    params = {"q": "나중에", "my": ["org_dev", "gen20"], "bg": ["gen50"]}
    d = (await client.get("/api/lookup", params=params)).json()["data"]
    assert d["mine"]["group"] == "org_dev" and "백로그" in d["meaning"]
    assert [o["group"] for o in d["others"]][:1] == ["gen20"]  # 내 세대 sense는 '다른 데서는'으로
    d = (await client.get("/api/lookup", params={"q": "나중에", "my": ["gen20", "org_dev"]})).json()["data"]
    assert d["mine"]["group"] == "gen20"


async def test_partial_word_falls_back_to_dictionary_prefix(client, fake_llm):
    """'스파이크' → 탐지는 못 덮지만 사전의 '스파이크 치다'를 보여 준다 (AI 조사로 새지 않는다). 1글자는 정확 일치만."""
    params = {"q": "스파이크", "my": ["org_dev"], "bg": ["org_sales"]}
    d = (await client.get("/api/lookup", params=params)).json()["data"]
    assert d["basis"] == "사전" and d["term"] == "스파이크 치다" and d["mine"]["group"] == "org_dev"
    assert d["hint"].startswith("'스파이크'(으)로 찾은 사전 표현 '스파이크 치다'예요.")
    assert fake_llm.prompts == []
    d = (await client.get("/api/lookup", params={"q": "쿵", "my": ["org_dev"]})).json()["data"]
    assert d["term"] is None and d["basis"] == "모름"
    # ADR-012: 1글자 표제어('킵')는 부분 일치는 안 하지만 정확히 같은 표제어·변이형이면 사전 히트
    d = (await client.get("/api/lookup", params={"q": "킵", "my": ["org_dev"], "bg": ["gen20"]})).json()["data"]
    assert d["term"] == "킵" and d["mine"]["group"] == "org_dev" and d["others"][0]["group"] == "gen20"


async def test_dictionary_hit_without_my_sense_falls_back_to_others(client):
    d = (await client.get("/api/lookup", params={"q": "나중에 ", "my": ["org_sales"]})).json()["data"]
    assert d["mine"] is None and d["others"] and d["basis"] == "사전"
    assert d["meaning"] == d["others"][0]["meaning"] and "우리 조직 사전엔 아직 없는" in d["hint"]
    assert d["confidence"] <= 0.5


async def test_logged_in_user_defaults_to_own_groups(client):
    u = await signup(client)
    r = await client.put(
        "/api/me/groups", json={"my": {"gen": "gen30", "orgs": ["org_dev"]}, "target": {}}, headers=u["headers"]
    )
    assert r.status_code == 200, r.text  # ADR-011: 이전 조직·세대는 선택 → 비면 내 집단으로
    me = (await client.get("/api/me", headers=u["headers"])).json()["data"]
    assert me["my"]["orgs"] == ["org_dev"] and me["target"]["orgs"] == ["org_dev"]
    d = (await client.get("/api/lookup", params={"q": "나중에"}, headers=u["headers"])).json()["data"]
    assert d["mine"]["group"] == "org_dev"


async def test_unknown_word_is_researched_once_then_served_from_knowledge(client, fake_llm, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "RESEARCH_ENABLED", True)
    fake_llm.responder = lambda n, p: RESEARCHED if n == "research" else {}
    # test_grounded가 '야르렁'을 지식DB·사전에 올리므로 이 파일만의 표현을 쓴다
    d = (await client.get("/api/lookup", params={"q": "뾰로롱짱", "my": ["org_dev"]})).json()["data"]
    assert [n for n, _ in fake_llm.prompts] == ["research"] and "[표현] 뾰로롱짱" in fake_llm.prompts[0][1]
    assert d["term"] is None and d["basis"] == "지식DB" and d["meaning"] == RESEARCHED["meaning"]
    assert d["confidence"] <= s.RESEARCH_CONF_MAX and d["sources"][0]["url"].startswith("https://")
    assert d["hint"].startswith("AI가 최신 정보로 조사한 뜻이에요(출처 1개)")
    assert d["others"][0]["label"] == "어감" and d["examples"] == RESEARCHED["examples"]
    async with get_sessionmaker()() as db:
        assert (await db.execute(select(LlmKnowledge).where(LlmKnowledge.key == "뾰로롱짱"))).scalar_one().known
    fake_llm.prompts.clear()
    d2 = (await client.get("/api/lookup", params={"q": "뾰로롱짱", "my": ["org_dev"]})).json()["data"]
    assert fake_llm.prompts == [] and d2["basis"] == "지식DB" and d2["meaning"] == d["meaning"]


async def test_unknown_word_without_any_source_is_honest(client, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "RESEARCH_ENABLED", True)
    fake_llm.responder = lambda n, p: {"known": False, "note": "오타 가능성"} if n == "research" else {}
    d = (await client.get("/api/lookup", params={"q": "꾸엥꾸엥 짜르르", "my": ["org_dev"]})).json()["data"]
    assert d["basis"] == "모름" and d["meaning"] == "" and d["confidence"] <= get_settings().UNKNOWN_CONF_MAX
    assert "확인되는 뜻이 없어요" in d["hint"]


async def test_research_disabled_is_still_honest_not_error(client, fake_llm):
    d = (await client.get("/api/lookup", params={"q": "꾸물텅이", "my": ["org_dev"]})).json()["data"]
    assert d["basis"] == "모름" and fake_llm.prompts == []


async def test_blank_or_symbol_query_is_rejected(client):
    r = await client.get("/api/lookup", params={"q": "ㅋㅋㅋ!!", "my": ["org_dev"]})
    assert r.status_code in (200, 400)
    r = await client.get("/api/lookup", params={"q": "   ", "my": ["org_dev"]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_trial_can_lookup_but_save_needs_login(anon):
    h = {"X-Trial-Token": "trial-lookup-000001"}
    r = await anon.get("/api/lookup", params={"q": "나중에", "my": ["org_dev"]}, headers=h)
    assert r.status_code == 200 and r.json()["data"]["basis"] == "사전"
    r = await anon.post(
        "/api/lookup/save", json={"term": "나중에", "meaning": "백로그로 미룬다", "my_group": "org_dev"}, headers=h
    )
    assert r.status_code == 401


async def test_save_creates_quiz_cards_that_show_up_today(client):
    u = await signup(client)
    look = (await client.get("/api/lookup", params={"q": "나중에", "my": ["org_dev"], "bg": ["gen20"]})).json()["data"]
    body = {
        "term": look["term"],
        "meaning": look["mine"]["meaning"],
        "my_group": "org_dev",
        "other_meaning": look["others"][0]["meaning"],
        "team_phrases": look["team_phrases"],
        "origin_group": look["others"][0]["group"],
    }
    r = await client.post("/api/lookup/save", json=body, headers=u["headers"])
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["cards"] == 2 and len(d["card_ids"]) == 2 and d["already"] is False
    today = (await client.get("/api/cards/today", headers=u["headers"])).json()["data"]
    mine = [c for c in today["cards"] if c["front"] == "나중에"]
    assert {c["question"] for c in mine} == {"개발팀에서 이 말의 뜻은?", "개발팀 말로는?"}
    word = next(c for c in mine if c["question"].endswith("뜻은?"))
    texts = {o["text"]: o["correct"] for o in word["options"]}
    assert texts[look["mine"]["meaning"]] is True and texts[look["others"][0]["meaning"]] is False
    phrase = next(c for c in mine if c["question"] == "개발팀 말로는?")
    assert any(o["correct"] and o["text"] == look["team_phrases"][0] for o in phrase["options"])
    assert all(len(c["options"]) == 2 for c in mine)
    # 같은 말을 다시 저장하면 중복 카드 없음
    d2 = (await client.post("/api/lookup/save", json=body, headers=u["headers"])).json()["data"]
    assert d2["cards"] == 0 and d2["already"] is True
    # 마이페이지 '저장' = 표현 기준 1 (카드 2장이어도), 시드 복사본은 세지 않는다
    me = (await client.get("/api/me", headers=u["headers"])).json()["data"]
    assert me["stats"]["saved"] == 1


async def test_save_without_team_phrases_makes_one_card_with_distractor(client, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "RESEARCH_ENABLED", True)
    fake_llm.responder = lambda n, p: RESEARCHED if n == "research" else {}
    u = await signup(client)
    # 저장은 사전·지식DB 근거가 있어야 한다(10주차 D-01): 먼저 조회로 조사 → 그 뜻으로 저장
    look = (await client.get("/api/lookup", params={"q": "꾸르릉빔", "my": ["org_dev"]}, headers=u["headers"])).json()[
        "data"
    ]
    body = {"term": "꾸르릉빔", "meaning": look["meaning"], "my_group": "org_dev"}
    d = (await client.post("/api/lookup/save", json=body, headers=u["headers"])).json()["data"]
    assert d["cards"] == 1
    r = await client.post("/api/lookup/save", json={**body, "my_group": "nope"}, headers=u["headers"])
    assert r.status_code == 400


# ---------- 수위 높은 표현 가리기 (safe 토글) ----------
RAW_SENTS = [
    "아 꾸물텅이 진짜 ㅅㅂ 짜증나",
    "꾸물텅이 존나 웃기네",
    "꾸물텅이 왜 이럼 ㅋㅋ",
    "오늘도 꾸물텅이 각 ㅂㅅ같이",
]


async def _seed_sents(code: str, sents: list[str]) -> None:
    async with get_sessionmaker()() as db:
        src = (await db.execute(select(CorpusSource).where(CorpusSource.code == code))).scalar_one_or_none()
        if src is None:
            src = CorpusSource(code=code, name="픽스처", kind="file", group_priors={"gen20": 1.0})
            db.add(src)
            await db.flush()
        for i, t in enumerate(sents):
            h = hashlib.sha1(t.encode()).hexdigest()
            if (await db.execute(select(CorpusDoc).where(CorpusDoc.text_hash == h))).first():
                continue
            doc = CorpusDoc(source_id=src.id, external_id=f"l{i}", kind="comment", text_hash=h, text=t)
            db.add(doc)
            await db.flush()
            db.add(CorpusSent(doc_id=doc.id, source_id=src.id, idx=0, text=t, n_chars=len(t), quality=0.8))
        await db.commit()


async def _purge_sents(code: str) -> None:
    async with get_sessionmaker()() as db:
        src = (await db.execute(select(CorpusSource).where(CorpusSource.code == code))).scalar_one_or_none()
        if src is not None:
            await db.delete(src)
            await db.commit()


async def test_safe_toggle_hides_explicit_corpus_examples(client, fake_llm):
    """사전에 없는 말의 말뭉치 사용례: safe(기본)면 욕설 문장은 숨기고 가린 수를 알려 준다, safe=0이면 그대로."""
    await _seed_sents("fx_lookup_safe", RAW_SENTS)
    try:
        d = (await client.get("/api/lookup", params={"q": "꾸물텅이", "my": ["org_dev"]})).json()["data"]
        assert d["safe"] is True and d["evidence_count"] >= 3
        assert d["hidden"] >= 1 and all("ㅅㅂ" not in x and "존나" not in x and "ㅂㅅ" not in x for x in d["examples"])
        raw = (await client.get("/api/lookup", params={"q": "꾸물텅이", "my": ["org_dev"], "safe": "0"})).json()["data"]
        assert raw["safe"] is False and raw["hidden"] == 0 and len(raw["examples"]) >= 2
        assert any(("ㅅㅂ" in x) or ("존나" in x) or ("ㅂㅅ" in x) for x in raw["examples"])
        assert fake_llm.prompts == []
    finally:
        await _purge_sents("fx_lookup_safe")


async def test_safe_toggle_hides_explicit_dictionary_entries(client):
    """사전 목록·상세도 같은 토글: 수위 높은 표제어는 목록에서 빠지고, 찾기는 explicit 표시를 준다."""
    from tests.conftest import CODE2ID

    async with get_sessionmaker()() as db:
        term = SlangTerm(surface="씨발롬", variants=[], lang="ko", status="verified", source="seed")
        db.add(term)
        await db.flush()
        gid_dev = CODE2ID["org_dev"]
        db.add(Sense(term_id=term.id, group_id=gid_dev, meaning="거친 욕", register="욕설", polarity=-1))
        await db.commit()
        tid = term.id
    try:
        from app.services import lexicon_service

        async with get_sessionmaker()() as db:
            await lexicon_service.get_index(db, force=True)
        assert (await client.get("/api/dict", params={"q": "씨발롬"})).json()["data"] == []
        shown = (await client.get("/api/dict", params={"q": "씨발롬", "safe": "0"})).json()["data"]
        assert [t["term"] for t in shown] == ["씨발롬"]
        d = (await client.get("/api/lookup", params={"q": "씨발롬", "my": ["org_dev"]})).json()["data"]
        assert d["basis"] == "사전" and d["explicit"] is True and d["meaning"]  # 찾은 말 자체는 보여 주되 표시한다
    finally:
        async with get_sessionmaker()() as db:
            t = await db.get(SlangTerm, tid)
            if t is not None:
                await db.delete(t)
                await db.commit()
        async with get_sessionmaker()() as db:
            await lexicon_service.get_index(db, force=True)


async def test_today_fills_with_my_org_words_before_generic_seeds(client):
    """ADR-011: 카드가 모자라면 우리 조직 사전의 '{조직}에서 이 말의 뜻은?' 카드로 먼저 채운다."""
    from tests.helpers import set_groups

    u = await signup(client)
    await set_groups(client, u["headers"], my=("gen30", ["org_dev"]), target=(None, [], None))
    today = (await client.get("/api/cards/today", headers=u["headers"])).json()["data"]
    assert len(today["cards"]) == 5
    questions = [c["question"] for c in today["cards"]]
    assert all(q == "개발팀에서 이 말의 뜻은?" for q in questions), questions
    assert all(c["label"] == "단어 카드 · 개발팀 말" and len(c["options"]) == 3 for c in today["cards"])
    assert all(c["quiz"] == "meaning" and c["term_id"] and c["context"] for c in today["cards"])  # ADR-012 맥락
    assert "찢었다" not in [c["front"] for c in today["cards"]]  # 20대→50대 시드는 뒤로
    card = today["cards"][0]
    assert any(o["correct"] for o in card["options"]) and card["explanation"].endswith("의 뜻")
    # 방금 저장한 카드는 자동 추천 카드보다 앞에 온다
    body = {"term": "나중에", "meaning": "백로그로 미룬다", "my_group": "org_dev", "team_phrases": ["일단 킵"]}
    assert (await client.post("/api/lookup/save", json=body, headers=u["headers"])).status_code == 200
    today2 = (await client.get("/api/cards/today", headers=u["headers"])).json()["data"]
    assert [c["front"] for c in today2["cards"]][:2] == ["나중에", "나중에"]
