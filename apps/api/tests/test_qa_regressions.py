"""QA(Phase 1) 발견 사항 회귀 테스트: 임베딩 실패, 실제 어댑터 타임아웃, 원문 유출, 외국어 전용 정확 일치, 동시 저장."""

import asyncio

from sqlalchemy import func, select

from app.ai.embed import get_embedder
from app.ai.llm import LLM, LLMTimeout
from app.db import get_sessionmaker
from app.models import Card, SlangTerm, Translation
from app.settings import get_settings
from tests.conftest import tr_body

GOOD = {
    "phrase": "오늘 물이 제대로 올랐네",
    "meaning": "실력이 최고조",
    "mood": "감탄",
    "register": "칭찬",
    "foreign": {},
    "context_hint": "",
    "used_terms": [],
    "key_terms": [],
}


async def test_embed_failure_skips_rag_not_500(client, fake_llm, monkeypatch):
    fake_llm.responder = lambda n, p: GOOD
    emb = get_embedder()
    for exc in (TimeoutError("embed slow"), RuntimeError("401 auth")):

        async def boom(texts, kind="passage", _e=exc):
            raise _e

        monkeypatch.setattr(emb, "embed", boom)
        r = await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 완전 찢었음"))
        assert r.status_code == 200 and r.json()["data"]["phrase"] == GOOD["phrase"]
        assert "[상대 집단 예문]\n(없음)" in fake_llm.prompts[-1][1]


class _Slow:
    class chat:  # noqa: N801
        class completions:  # noqa: N801
            @staticmethod
            async def create(**kw):
                await asyncio.sleep(5)


async def test_real_adapter_timeout_falls_back(client, monkeypatch):
    from app.ai.llm import get_llm
    from app.main import app

    llm = LLM.__new__(LLM)
    llm.provider, llm.model, llm.enabled, llm.client, llm.calls = "ollama", "x", True, _Slow(), 0
    monkeypatch.setattr(get_settings(), "LLM_TIMEOUT_S", 0.5)
    app.dependency_overrides[get_llm] = lambda: llm
    t0 = asyncio.get_running_loop().time()
    body = (await client.post("/api/translate", json=tr_body("폼 미쳤다 ㅋㅋ 오늘 완전 찢었음"))).json()
    assert asyncio.get_running_loop().time() - t0 < 2.0
    assert body["error"]["code"] == "LLM_TIMEOUT" and "물이" in body["data"]["phrase"]


async def test_original_not_copied_via_llm_fields(client, fake_llm):
    """LLM이 key_terms·meaning·context_hint에 입력 문장을 통째로 내도 원문이 사전·카드·기록에 남지 않는다."""
    original = "우리 팀장님 오늘 회의에서 완전 킹받게 하셨음"
    fake_llm.responder = lambda n, p: (
        {**GOOD, "key_terms": [original, "킹받게"], "context_hint": original, "meaning": original}
        if n == "translate"
        else LLMTimeout("x")
    )
    d = (await client.post("/api/translate", json=tr_body(original))).json()["data"]
    await client.post(f"/api/translate/{d['id']}/save")
    async with get_sessionmaker()() as db:
        cards = [
            {"front": c.front, "meaning": c.meaning}
            for c in (await db.execute(select(Card).where(Card.source_translation_id == int(d["id"][3:])))).scalars()
        ]
    async with get_sessionmaker()() as db:
        row = await db.get(Translation, int(d["id"][3:]))
        terms = [
            t
            for (t,) in (
                await db.execute(select(SlangTerm.surface).where(SlangTerm.source_translation_id == row.id))
            ).all()
        ]
    assert row.input_text is None and original not in str(row.output)
    assert terms == ["킹받게"]  # 짧은 표현 조각만 후보로
    assert all(original not in (c["front"] + c["meaning"]) for c in cards)


async def test_untranslated_echo_is_gloss_and_not_stored(client, fake_llm):
    original = "오늘 회의 너무 길어서 기 빨림"
    fake_llm.responder = lambda n, p: {**GOOD, "phrase": original}
    d = (await client.post("/api/translate", json=tr_body(original))).json()["data"]
    assert fake_llm.calls == 2  # 원문을 그대로 돌려주면 뜻풀이와 같이 1회 재생성
    async with get_sessionmaker()() as db:
        row = await db.get(Translation, int(d["id"][3:]))
    assert original not in str(row.output)


async def test_foreign_only_target_exact_match_is_dict(client, fake_llm):
    r = await client.post("/api/translate", json=tr_body("폼 미쳤다", src=["gen20"], tgt=["lang_en_genz"]))
    d = r.json()["data"]
    assert fake_llm.calls == 0 and d["answered_by"] == "dict"
    assert d["phrase"] in ("he's cooking", "on fire") and d["foreign"] == {}


async def test_concurrent_save_creates_one_set(client, fake_llm):
    fake_llm.responder = lambda n, p: GOOD if n == "translate" else LLMTimeout("x")
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    await asyncio.gather(*[client.post(f"/api/translate/{d['id']}/save") for _ in range(3)])
    async with get_sessionmaker()() as db:
        n = (
            await db.execute(
                select(func.count()).select_from(Card).where(Card.source_translation_id == int(d["id"][3:]))
            )
        ).scalar()
    assert n == 2
