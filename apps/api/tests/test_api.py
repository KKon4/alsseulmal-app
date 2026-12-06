"""번역 파이프라인 인수 조건 + QA 회귀 시나리오 (본 개발 계약):
'폼 미쳤다' 번역이 뜻풀이 없이 상대 집단 문장 / 사전 정확 일치 시 LLM 미호출 /
원문 저장 꺼짐일 때 input_text null / LLM 타임아웃 시 사전 결과.
"""

from app.ai.llm import LLMTimeout
from app.db import get_sessionmaker
from app.models import Translation
from tests.conftest import CODE2ID, ctx_body, tr_body

GOOD = {
    "phrase": "오늘 물이 제대로 올랐네, 아주 날아다녔어",
    "meaning": "실력이 최고조",
    "mood": "감탄",
    "register": "칭찬",
    "foreign": {"lang_en_genz": "he's cooking today"},
    "context_hint": "팀장이 팀원에게 쓰면 가벼운 칭찬",
    "used_terms": ["폼 미쳤다", "찢었다"],
    "key_terms": ["폼 미쳤다", "찢었음"],
}


async def _row(tid: str) -> Translation:
    async with get_sessionmaker()() as db:
        row = await db.get(Translation, int(tid.removeprefix("tr_")))
        assert row is not None
        return row


async def test_health(anon):
    r = await anon.get("/health")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["db"] is True
    r = await anon.get("/api/health")
    assert r.json()["data"]["db"] is True and r.json()["error"] is None


async def test_groups_public(anon):
    data = (await anon.get("/api/groups")).json()["data"]
    assert {"gen20", "gen50", "org_dev", "lang_en_genz"} <= {g["code"] for g in data}
    assert set(data[0]) == {"id", "axis", "code", "label"}


async def test_translate_needs_login_or_trial(anon):
    r = await anon.post("/api/translate", json=tr_body("폼 미쳤다"))
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"


async def test_validation_error_envelope(client):
    r = await client.post("/api/translate", json={**tr_body("x"), "text": "  "})
    assert r.status_code == 422 and r.json()["data"] is None and r.json()["error"]["code"] == "VALIDATION_ERROR"
    r = await client.post("/api/translate", json={**tr_body("폼 미쳤다"), "src_group_ids": [99999]})
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_exact_dict_match_skips_llm(client, fake_llm):
    """회귀 2: 사전 정확 일치 시 LLM 미호출 + 회귀 1: 뜻풀이 없이 상대 집단 문장."""
    fake_llm.responder = lambda n, p: GOOD
    body = (await client.post("/api/translate", json=tr_body("폼 미쳤다 ㅋㅋㅋ"))).json()
    d = body["data"]
    assert body["error"] is None and fake_llm.calls == 0 and d["answered_by"] == "dict"
    assert "물이 제대로 올랐네" in d["phrase"] or "물이 올랐다" in d["phrase"]
    assert "뜻" not in d["phrase"]
    assert d["sources"][0]["term"] == "폼 미쳤다" and d["sources"][0]["group"] == "gen20"
    assert d["confidence"] >= 0.6


async def test_variant_spacing_matches(client, fake_llm):
    r = await client.post("/api/translate", json=tr_body("폼미쳤다"))
    assert r.json()["data"]["answered_by"] == "dict" and fake_llm.calls == 0


async def test_sentence_goes_to_llm_with_hits_and_examples(client, fake_llm):
    fake_llm.responder = lambda n, p: GOOD
    d = (
        await client.post(
            "/api/translate", json=tr_body("폼 미쳤다 ㅋㅋ 오늘 완전 찢었음", tgt=["gen50", "lang_en_genz"])
        )
    ).json()["data"]
    assert fake_llm.calls == 1
    name, prompt = fake_llm.prompts[0]
    assert name == "translate"
    assert "물이 제대로 올랐네" in prompt  # 사전 히트의 등가 표현 주입
    assert "[상대 집단 예문]\n- (" in prompt  # RAG 예문 주입
    assert "비유·관용 표현 선호" in prompt  # groups.style → [집단 프로필]
    assert d["phrase"] == GOOD["phrase"] and d["answered_by"] == "llm"
    assert d["foreign"] == {"lang_en_genz": "he's cooking today"} and d["gloss_regenerated"] is False


async def test_gloss_is_regenerated_once(client, fake_llm):
    answers = iter([{**GOOD, "phrase": "'폼 미쳤다'는 실력이 최고라는 뜻이에요"}, GOOD])
    fake_llm.responder = lambda n, p: next(answers)
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert fake_llm.calls == 2 and fake_llm.prompts[1][0] == "translate_retry"
    assert "설명문이었습니다" in fake_llm.prompts[1][1]
    assert d["gloss_regenerated"] is True and d["phrase"] == GOOD["phrase"]


async def test_llm_timeout_falls_back_to_dict(client, fake_llm):
    """회귀 4."""
    fake_llm.responder = lambda n, p: LLMTimeout("slow")
    body = (await client.post("/api/translate", json=tr_body("폼 미쳤다 ㅋㅋ 오늘 완전 찢었음"))).json()
    assert body["error"]["code"] == "LLM_TIMEOUT" and body["data"]["answered_by"] == "fallback"
    assert "물이 제대로 올랐네" in body["data"]["phrase"] and "날아다녔어" in body["data"]["phrase"]


async def test_no_llm_still_works(client, fake_llm):
    fake_llm.enabled = False
    body = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()
    assert body["data"]["phrase"] and body["error"]["code"] == "LLM_UNAVAILABLE"
    body = (await client.post("/api/translate", json=tr_body("완전히 처음 보는 문장입니다"))).json()
    assert body["data"]["phrase"] == "" and body["error"]["hint"] == "사전에 없는 말이에요"
    body = (await client.post("/api/translate", json=tr_body("폼 미쳤다"))).json()
    assert body["error"] is None and body["data"]["answered_by"] == "dict"


async def test_input_text_null_by_default(client, fake_llm):
    """회귀 3: 원문 저장 꺼짐 → input_text null (해시만), 켜면 저장."""
    fake_llm.responder = lambda n, p: GOOD
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    row = await _row(d["id"])
    assert row.input_text is None and len(row.input_hash or "") == 64
    await client.patch("/api/me/settings", json={"save_original": True})
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert (await _row(d["id"])).input_text == "폼 미쳤다 오늘 찢었음"


async def test_conjugated_form_hits_dictionary(client, fake_llm):
    fake_llm.responder = lambda n, p: GOOD
    d = (await client.post("/api/translate", json=tr_body("김 대리님 요즘 폼 미쳤던데요"))).json()["data"]
    assert any(s["term"] == "폼 미쳤다" for s in d["sources"])
    assert "물이 제대로 올랐네" in fake_llm.prompts[0][1]


async def test_save_uses_llm_cards_when_valid(client, fake_llm):
    llm_cards = {
        "cards": [
            {
                "kind": "word",
                "front": "찢었다",
                "meaning": "압도적으로 잘했다",
                "question": "50대 말로는?",
                "options": [{"text": "물이 올랐다", "correct": True}, {"text": "큰일 났다", "correct": False}],
                "explanation": "'큰일 났다'는 걱정의 말",
            },
            {
                "kind": "sentence",
                "front": "오늘 물이 제대로 올랐네",
                "meaning": "실력이 최고조",
                "question": "이 말의 뜻은?",
                "options": [{"text": "실력이 최고조", "correct": True}, {"text": "몸이 안 좋다", "correct": False}],
                "explanation": "다른 뜻",
            },
        ]
    }
    fake_llm.responder = lambda n, p: GOOD if n == "translate" else llm_cards
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    job = (await client.post(f"/api/translate/{d['id']}/save")).json()["data"]
    res = (await client.get(f"/api/jobs/{job['job_id']}")).json()["data"]
    assert res["status"] == "done" and len(res["result"]["cards"]) == 2
    today = (await client.get("/api/cards/today")).json()["data"]["cards"]
    assert {"찢었다", "오늘 물이 제대로 올랐네"} <= {c["front"] for c in today}
    cards_prompt = [p for n, p in fake_llm.prompts if n == "cards"][0]
    assert "input" not in cards_prompt.split("[번역 결과]")[1].split("[오답")[0]  # 원문은 카드 프롬프트에 안 감


async def test_dict_list_search_and_group(client):
    data = (await client.get("/api/dict")).json()["data"]
    assert len(data) >= 100 and set(data[0]) == {"term_id", "term", "meaning", "group", "status"}
    spike = (await client.get("/api/dict", params={"q": "스파이크"})).json()["data"]
    assert {r["group"] for r in spike} >= {"org_dev", "org_sales"}
    dev = (await client.get("/api/dict", params={"q": "스파이크", "group": "org_dev"})).json()["data"]
    assert {r["group"] for r in dev} == {"org_dev"}


async def test_context_uses_dict_basis(client, fake_llm):
    fake_llm.enabled = False
    d = (await client.post("/api/context", json=ctx_body("검토해 보겠습니다."))).json()["data"]
    now, prev = d["comparisons"]
    assert now["role"] == "now" and now["group"] == "org_dev" and now["basis"] == "사전" and now["polarity"] == -1
    assert prev["role"] == "prev" and prev["group"] == "org_plan" and prev["polarity"] == 1
    assert "참고용" in d["recommendation"]["why"]


async def test_context_llm_basis_forced_by_dict(client, fake_llm):
    fake_llm.responder = lambda n, p: {
        "comparisons": [
            {"group": "org_dev", "verdict": "사실상 거절", "detail": "설득 필요", "basis": "추정", "polarity": -1},
            {"group": "org_new", "verdict": "긍정 검토", "detail": "회신 대기", "basis": "사전", "polarity": 1},
        ],
        "recommendation": {
            "say": "A안이 어려우면 B안으로 줄여서 갈 수도 있는데, 언제쯤 결정되실까요?",
            "why": "대안 2개",
        },
        "chips": {"relation": "팀장→팀원", "situation": "예산 요청", "mood": "신중"},
    }
    d = (await client.post("/api/context", json=ctx_body("검토해 보겠습니다.", src=("gen20", "org_new")))).json()[
        "data"
    ]
    assert d["comparisons"][0]["basis"] == "사전" and d["comparisons"][1]["basis"] == "추정"
    assert d["chips"]["situation"] == "예산 요청" and "참고용" in d["recommendation"]["why"]
    assert CODE2ID["org_dev"]
