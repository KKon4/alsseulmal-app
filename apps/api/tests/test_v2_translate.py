"""번역 (S2·S3): 회귀 4개를 새 인증 계약으로 + SSE + 예산 + 요청 한도 + GET /translate/{id}."""

import json

from sqlalchemy import select

from app.ai.llm import LLMTimeout
from app.db import get_sessionmaker
from app.models import Translation
from app.services import ratelimit
from tests.helpers import gid, signup

GOOD = {
    "phrase": "오늘 물이 제대로 올랐네, 아주 날아다녔어",
    "meaning": "실력이 최고조",
    "mood": "감탄",
    "register": "칭찬",
    "foreign": {"lang_en_genz": "he's cooking today"},
    "context_hint": "가벼운 칭찬",
    "used_terms": ["폼 미쳤다"],
    "key_terms": ["폼 미쳤다", "찢었음"],
}


async def _body(client, text, src=("gen20", "org_new"), tgt=("gen50", "org_dev"), stream=False):
    return {
        "text": text,
        "src_group_ids": [await gid(client, c) for c in src],
        "tgt_group_ids": [await gid(client, c) for c in tgt],
        "stream": stream,
    }


async def _row(tid: str) -> Translation:
    async with get_sessionmaker()() as db:
        row = await db.get(Translation, int(tid.removeprefix("tr_")))
        assert row is not None
        return row


async def test_exact_match_no_llm_and_input_text_null(client, fake_llm):
    u = await signup(client)
    fake_llm.responder = lambda n, p: GOOD
    r = await client.post("/api/translate", json=await _body(client, "폼 미쳤다 ㅋㅋ"), headers=u["headers"])
    d = r.json()["data"]
    assert fake_llm.calls == 0 and d["answered_by"] == "dict" and "물이" in d["phrase"]
    row = await _row(d["id"])
    assert row.input_text is None and row.input_hash and row.user_id == u["user"]["id"]
    assert row.matched_term_ids


async def test_save_original_setting_stores_text(client, fake_llm):
    u = await signup(client)
    await client.patch("/api/me/settings", json={"save_original": True}, headers=u["headers"])
    fake_llm.responder = lambda n, p: GOOD
    d = (
        await client.post("/api/translate", json=await _body(client, "폼 미쳤다 오늘 찢었음"), headers=u["headers"])
    ).json()["data"]
    row = await _row(d["id"])
    assert row.input_text == "폼 미쳤다 오늘 찢었음" and row.input_hash is None


async def test_llm_path_and_timeout_fallback(client, fake_llm):
    u = await signup(client)
    fake_llm.responder = lambda n, p: GOOD
    d = (
        await client.post("/api/translate", json=await _body(client, "폼 미쳤다 오늘 찢었음"), headers=u["headers"])
    ).json()["data"]
    assert d["answered_by"] == "llm" and d["phrase"] == GOOD["phrase"]
    fake_llm.responder = lambda n, p: LLMTimeout("slow")
    b = (
        await client.post("/api/translate", json=await _body(client, "폼 미쳤다 오늘 찢었음"), headers=u["headers"])
    ).json()
    assert b["error"]["code"] == "LLM_TIMEOUT" and "물이" in b["data"]["phrase"]


async def test_get_translation_owner_only(client, fake_llm):
    u, other = await signup(client), await signup(client)
    d = (await client.post("/api/translate", json=await _body(client, "폼 미쳤다"), headers=u["headers"])).json()[
        "data"
    ]
    assert (await client.get(f"/api/translate/{d['id']}", headers=u["headers"])).json()["data"]["phrase"] == d["phrase"]
    assert (await client.get(f"/api/translate/{d['id']}", headers=other["headers"])).status_code == 404


def _events(text: str) -> list[tuple[str, dict]]:
    out, ev = [], None
    for line in text.splitlines():
        if line.startswith("event:"):
            ev = line.split(":", 1)[1].strip()
        elif line.startswith("data:") and ev:
            out.append((ev, json.loads(line.split(":", 1)[1].strip())))
            ev = None
    return out


async def test_sse_order_and_tokens(client, fake_llm):
    u = await signup(client)
    fake_llm.responder = lambda n, p: GOOD
    r = await client.post(
        "/api/translate", json=await _body(client, "폼 미쳤다 오늘 찢었음", stream=True), headers=u["headers"]
    )
    assert r.headers["content-type"].startswith("text/event-stream")
    evs = _events(r.text)
    names = [e for e, _ in evs]
    assert names[0] == "meta" and names[-2] == "fields" and names[-1] == "done"
    assert all(n == "token" for n in names[1:-2]) and len(names) > 4  # 여러 조각
    assert "".join(d["text"] for e, d in evs if e == "token") == GOOD["phrase"]
    assert evs[0][1]["id"].startswith("tr_") and evs[0][1]["sources"]
    assert evs[-1][1]["phrase"] == GOOD["phrase"] and "confidence" in evs[-1][1]
    row = await _row(evs[0][1]["id"])
    assert row.output["phrase"] == GOOD["phrase"] and row.first_token_ms is not None


async def test_sse_gloss_regenerates_and_done_carries_phrase(client, fake_llm):
    u = await signup(client)
    answers = iter([{**GOOD, "phrase": "'폼 미쳤다'는 실력이 최고라는 뜻이에요"}, GOOD])
    fake_llm.responder = lambda n, p: next(answers)
    evs = _events(
        (
            await client.post(
                "/api/translate", json=await _body(client, "폼 미쳤다 오늘 찢었음", stream=True), headers=u["headers"]
            )
        ).text
    )
    done = evs[-1][1]
    assert done["gloss_regenerated"] is True and done["phrase"] == GOOD["phrase"]


async def test_sse_dict_only(client, fake_llm):
    u = await signup(client)
    evs = _events(
        (
            await client.post(
                "/api/translate", json=await _body(client, "폼 미쳤다", stream=True), headers=u["headers"]
            )
        ).text
    )
    assert [e for e, _ in evs] == ["meta", "token", "fields", "done"] and fake_llm.calls == 0


async def test_budget_exceeded_dict_only(client, fake_llm, monkeypatch):
    from app.settings import get_settings

    u = await signup(client)
    fake_llm.responder = lambda n, p: GOOD
    async with get_sessionmaker()() as db:
        from app.services import budget

        monkeypatch.setattr(get_settings(), "MONTHLY_API_BUDGET_KRW", 1)
        monkeypatch.setattr(get_settings(), "LLM_PRICE_IN_PER_1K_KRW", 1000.0)
        await budget.record(db, 10, 0)
        await db.commit()
    b = (
        await client.post("/api/translate", json=await _body(client, "폼 미쳤다 오늘 찢었음"), headers=u["headers"])
    ).json()
    assert b["error"]["code"] == "BUDGET_EXCEEDED" and fake_llm.calls == 0 and b["data"]["phrase"]
    monkeypatch.setattr(get_settings(), "MONTHLY_API_BUDGET_KRW", 0)  # 다른 테스트에 영향 없게


async def test_rate_limit_429(client, fake_llm, monkeypatch):
    from app.settings import get_settings

    ratelimit.reset()
    monkeypatch.setattr(get_settings(), "RATE_TRANSLATE_PER_MIN", 2)
    u = await signup(client)
    body = await _body(client, "폼 미쳤다")
    for _ in range(2):
        assert (await client.post("/api/translate", json=body, headers=u["headers"])).status_code == 200
    r = await client.post("/api/translate", json=body, headers=u["headers"])
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED" and int(r.headers["Retry-After"]) >= 1
    ratelimit.reset()


async def test_logs_have_no_original_text(client, fake_llm, caplog):
    u = await signup(client)
    fake_llm.responder = lambda n, p: GOOD
    secret = "폼 미쳤다 비밀문장 오늘 찢었음"
    with caplog.at_level("INFO"):
        await client.post("/api/translate", json=await _body(client, secret), headers=u["headers"])
    assert "비밀문장" not in caplog.text and u["email"] not in caplog.text
    async with get_sessionmaker()() as db:
        rows = (await db.execute(select(Translation).where(Translation.user_id == u["user"]["id"]))).scalars()
        assert all(r.input_text is None for r in rows)
