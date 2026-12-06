"""ADR-010: 근거 기반 해석(Ground) · 독립 심판(Judge) · 모르는 말 솔직 응답 · 즉시 학습(Learn) · 응답 캐시.

사용자 테스트 사례: 줴줴이야(디시 밈, 말뭉치 85문장) · 야르렁 · 거제 야호(최근 밈) · 쩔수(감사 오탐으로 폐기됐던 표현).
"""

import asyncio
import hashlib
import json

from sqlalchemy import select

from app.ai.spotter import LexEntry, LexiconIndex
from app.db import get_sessionmaker
from app.models import CorpusDoc, CorpusSent, CorpusSource, Job, TermCandidate, Translation
from app.services import evidence_service as es
from app.services import translate_service as ts
from app.settings import get_settings
from tests.conftest import tr_body

UNKNOWN = {
    "phrase": "줴줴이야",
    "meaning": "",
    "mood": "중립",
    "register": "",
    "foreign": {},
    "context_hint": "",
    "used_terms": [],
    "key_terms": [],
    "ignored_terms": [],
    "resolution": [{"expr": "줴줴이야", "meaning": "", "basis": "모름", "confidence": 0.0}],
    "known": False,
}
FABRICATED = {
    "phrase": "허허, 이거 참 반갑구먼",
    "meaning": "신나거나 반가워서 내는 감탄",
    "mood": "감탄",
    "register": "감탄",
    "foreign": {},
    "context_hint": "",
    "used_terms": [],
    "key_terms": ["줴줴이야"],
    "ignored_terms": [],
    # 근거 없이 '지식'이라며 높은 확신으로 단언 — 심판이 잡아야 하는 사례
    # (확신이 낮으면 근거 규칙이 먼저 '모름'으로 만든다)
    "resolution": [{"expr": "줴줴이야", "meaning": "반가움", "basis": "지식", "confidence": 0.95}],
    "known": True,
}
GOOD = {
    "phrase": "오늘 물이 제대로 올랐네, 아주 날아다녔어",
    "meaning": "실력이 최고조",
    "mood": "감탄",
    "register": "칭찬",
    "foreign": {},
    "context_hint": "가벼운 칭찬",
    "used_terms": ["물이 제대로 올랐네"],
    "key_terms": ["폼 미쳤다"],
    "ignored_terms": [],
    "resolution": [{"expr": "폼 미쳤다", "meaning": "실력이 최고조", "basis": "사전", "confidence": 0.95}],
    "known": True,
}
SENTS = [
    "아~ 줴줴이야~ 요이~ ㅋㅋ",
    "엄 줴줴이야~ 캐릭터 쪼가리로 발작하는거 웃기네",
    "이게 ㄹㅇ 이제~ 줴줴이야~",
    "아 줴줴이야~~ 빠르게 담겜 준비하시죠",
    "도축건수 잡았노 줴줴이야",
]


async def _last_row() -> Translation:
    async with get_sessionmaker()() as db:
        return (await db.execute(select(Translation).order_by(Translation.id.desc()).limit(1))).scalar_one()


async def _purge_corpus(code: str = "fx_ground") -> None:
    """다른 모듈(test_mining)이 corpus_sents 전체 수를 세므로 픽스처 문장은 지운다 (source CASCADE)."""
    async with get_sessionmaker()() as db:
        src = (await db.execute(select(CorpusSource).where(CorpusSource.code == code))).scalar_one_or_none()
        if src is not None:
            await db.delete(src)
            await db.commit()


async def _seed_corpus(code: str = "fx_ground") -> None:
    async with get_sessionmaker()() as db:
        src = (await db.execute(select(CorpusSource).where(CorpusSource.code == code))).scalar_one_or_none()
        if src is None:
            src = CorpusSource(code=code, name="픽스처", kind="file", group_priors={"gen20": 0.8, "gen30": 0.2})
            db.add(src)
            await db.flush()
        for i, t in enumerate(SENTS):
            h = hashlib.sha1(t.encode()).hexdigest()
            if (await db.execute(select(CorpusDoc).where(CorpusDoc.text_hash == h))).first():
                continue
            doc = CorpusDoc(source_id=src.id, external_id=f"g{i}", kind="comment", text_hash=h, text=t)
            db.add(doc)
            await db.flush()
            db.add(CorpusSent(doc_id=doc.id, source_id=src.id, idx=0, text=t, n_chars=len(t), quality=0.8))
        await db.commit()


# ---------- ① 낯선 어절 고르기 ----------
def test_oov_candidates_skip_standard_words_and_catch_memes():
    idx = LexiconIndex([LexEntry(1, "갓생", (), status="verified")])
    text = "요즘 갓생 살려고 6시에 일어나요"
    assert es.oov_candidates(text, idx.spot(text)) == []  # 사전 표현은 span, 나머지는 표준어
    toks = es.oov_candidates("오늘 야르렁 보고 왔음", [])
    assert [t.token for t in toks] == ["야르렁"] and toks[0].reason in ("score", "tag")
    toks = es.oov_candidates("줴줴이야 ㅋㅋ", [])
    assert toks and toks[0].reason == "short_input" and toks[0].token == "줴줴이야"
    assert any(t.token == "줴줴" and t.reason == "score" for t in toks)  # 조사·어미를 뗀 꼴도 후보
    toks = es.oov_candidates("거제 야호", [])
    assert toks[0].token == "거제 야호" and toks[0].reason == "short_input"


# ---------- ② 모르는 말은 솔직하게 ----------
async def test_unknown_input_is_honest_and_not_recorded(client, fake_llm):
    fake_llm.responder = lambda n, p: UNKNOWN
    d = (await client.post("/api/translate", json=tr_body("줴줴이야"))).json()["data"]
    assert d["confidence"] <= get_settings().UNKNOWN_CONF_MAX
    assert d["meaning"] == "" and "커뮤니티에 물어보면" in d["context_hint"]
    assert d["answered_by"] == "llm" and d["phrase"] == "줴줴이야"  # 지어낸 번역 대신 입력 그대로
    name, prompt = fake_llm.prompts[0]
    assert name == "translate" and "[사전에 없는 표현의 실제 사용례]" in prompt and "모르는 말로 다뤄야 함" in prompt
    row = await _last_row()
    assert row.output["v2"]["unknown"] is True and row.output["v2"]["basis"] == "모름"
    assert row.output["phrase"] == "" and "줴줴" not in json.dumps(row.output, ensure_ascii=False)  # 원문 조각 미저장


async def test_guessy_meaning_without_evidence_is_downgraded_to_unknown(client, fake_llm):
    """LLM이 known을 안 적고 '…(으로 추정)' 식으로 쓴 뜻은 뜻이 아니다 (안전망)."""
    fake_llm.responder = lambda n, p: {
        **FABRICATED,
        "meaning": "반가워서 내는 감탄 (뜻이 분명하지 않은 신조 표현)",
        "resolution": [],
        "known": None,
    }
    d = (await client.post("/api/translate", json=tr_body("야르렁"))).json()["data"]
    assert d["confidence"] <= get_settings().UNKNOWN_CONF_MAX and d["meaning"] == ""


# ---------- ④ 독립 심판 ----------
async def test_judge_pass_keeps_output(client, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "JUDGE_ENABLED", True)
    fake_llm.responder = lambda n, p: GOOD if n != "judge" else {"verdict": "pass", "score": 0.9}
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 ㅋㅋ 오늘 완전 찢었음"))).json()["data"]
    assert d["phrase"] == GOOD["phrase"] and fake_llm.calls == 2
    assert [n for n, _ in fake_llm.prompts] == ["translate", "judge"]
    _, jp = fake_llm.prompts[1]
    assert "[근거]" in jp and "폼 미쳤다" in jp and GOOD["phrase"] in jp
    assert (await _last_row()).output["v2"]["judge"]["verdict"] == "pass"


async def test_judge_fabrication_regenerates_then_falls_to_unknown(client, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "JUDGE_ENABLED", True)

    def responder(name: str, prompt: str):
        if name == "judge":
            return {
                "fabricated": True,
                "meaning_preserved": False,
                "verdict": "revise",
                "score": 0.2,
                "fix": "근거 없음",
            }
        return FABRICATED  # translate · translate_retry 둘 다 지어낸다

    fake_llm.responder = responder
    d = (await client.post("/api/translate", json=tr_body("줴줴이야"))).json()["data"]
    assert [n for n, _ in fake_llm.prompts] == ["translate", "judge", "translate_retry", "judge"]
    assert "심판 결과" in fake_llm.prompts[2][1]  # 재생성 프롬프트에 심판 피드백
    assert d["confidence"] <= get_settings().UNKNOWN_CONF_MAX and d["meaning"] == ""
    assert d["phrase"] == "줴줴이야" and "커뮤니티에 물어보면" in d["context_hint"]


async def test_judge_unknown_verdict_short_circuits(client, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "JUDGE_ENABLED", True)
    fake_llm.responder = lambda n, p: FABRICATED if n != "judge" else {"verdict": "unknown", "score": 0.1}
    d = (await client.post("/api/translate", json=tr_body("야르렁"))).json()["data"]
    assert fake_llm.calls == 2 and d["confidence"] <= get_settings().UNKNOWN_CONF_MAX


# ---------- ② 말뭉치 근거 → 추정 표시, ⑤ 즉시 학습 ----------
async def test_corpus_evidence_in_prompt_estimate_cap_and_learning(client, fake_llm, monkeypatch):
    await _seed_corpus()
    try:
        await _corpus_evidence_flow(client, fake_llm, monkeypatch)
    finally:
        await _purge_corpus()


async def _corpus_evidence_flow(client, fake_llm, monkeypatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "LEARN_ENABLED", True)
    monkeypatch.setattr(s, "LEARN_DELAY_S", 0.01)
    draft = {
        "is_slang": True,
        "is_slur": False,
        "meaning": "디시인사이드에서 유행한 밈 추임새",
        "register": "농담",
        "polarity": 0,
        "variants": ["줴줴야"],
        "lemma": "줴줴이야",
        "pos": "감탄사",
        "nuance": "맥락 없이 끼워 넣는 장난스러운 추임새",
        "origin": "",
        "era": "2025~",
        "group_hint": "gen20",
        "example_sents": [0, 1],
        "confidence": 0.8,
    }
    est = {
        **FABRICATED,
        "phrase": "아이고 요놈 봐라 ㅎㅎ",
        "meaning": "장난스럽게 끼워 넣는 추임새",
        "resolution": [{"expr": "줴줴이야", "meaning": "밈 추임새", "basis": "말뭉치", "confidence": 0.6}],
    }
    fake_llm.responder = lambda n, p: draft if n == "draft_sense" else est
    d = (await client.post("/api/translate", json=tr_body("줴줴이야 ㅋㅋ"))).json()["data"]
    _, prompt = fake_llm.prompts[0]
    assert "말뭉치 사용례" in prompt and any(t[:12] in prompt for t in SENTS)  # 실제 문장이 근거로 들어감
    assert d["context_hint"].startswith("말뭉치") and d["confidence"] <= s.CORPUS_EST_CONF_MAX
    row = await _last_row()
    assert row.output["v2"]["basis"] == "말뭉치" and row.output["v2"]["evidence"][0]["count"] >= 3
    assert "token" not in row.output["v2"]["evidence"][0]  # 입력 조각은 기록하지 않는다
    # 피드백: 후보에 사용례가 붙었고, 즉시 학습 작업이 돌아 초안까지 남는다
    for _ in range(100):
        await asyncio.sleep(0.05)
        async with get_sessionmaker()() as db:
            job = (
                await db.execute(select(Job).where(Job.kind == "draft_term").order_by(Job.id.desc()).limit(1))
            ).scalar_one_or_none()
            if job is not None and job.status in ("done", "failed"):
                break
    assert job is not None and job.status == "done", job and job.error
    async with get_sessionmaker()() as db:
        cand = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "줴줴이야"))).scalar_one()
    assert cand.freq >= 3 and cand.freq_by_source.get("user_unknown", 0) >= 1 and cand.evidence
    assert cand.status in ("drafted", "promoted", "rejected") and (cand.draft or {}).get("meaning")
    assert "draft_sense" in [n for n, _ in fake_llm.prompts]


# ---------- 응답 캐시 ----------
async def test_cache_reuses_llm_output(client, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRANSLATE_CACHE_TTL_S", 3600)
    ts.cache_clear()
    try:
        fake_llm.responder = lambda n, p: GOOD
        body = tr_body("폼 미쳤다 ㅋㅋ 오늘 완전 찢었음")
        d1 = (await client.post("/api/translate", json=body)).json()["data"]
        d2 = (await client.post("/api/translate", json=body)).json()["data"]
        assert fake_llm.calls == 1 and d1["phrase"] == d2["phrase"] and d1["id"] != d2["id"]
        row = await _last_row()
        assert row.output["v2"]["cached"] is True
        # 상황 칩이 다르면 다른 키
        await client.post("/api/translate", json={**body, "mood": "급함"})
        assert fake_llm.calls == 2
    finally:
        ts.cache_clear()


# ---------- 지식DB (ADR-010 §5): 조사 → 축적 → 재사용 → 사전 승격 ----------
RESEARCHED = {
    "known": True,
    "meaning": "'야르렁 일어나라'로 시작하는 아침 기상 밈 구호",
    "nuance": "장난스럽게 잠을 깨울 때 외치는 말",
    "origin": "커뮤니티 밈",
    "era": "2025~",
    "register": "농담",
    "polarity": 0,
    "group_hint": "gen20",
    "examples": ["야르렁 일어나라 야르한 아침이다"],
    "sources": [{"title": "나무위키 야르렁", "url": "https://namu.wiki/w/야르렁"}],
    "confidence": 0.8,
}
USES_KNOWLEDGE = {
    **FABRICATED,
    "phrase": "허허, 일어나라고 깨우는 장난이구먼",
    "meaning": "장난스럽게 잠을 깨우는 밈 구호",
    "resolution": [{"expr": "야르렁", "meaning": "기상 밈 구호", "basis": "지식DB", "confidence": 0.8}],
}


async def test_research_stores_knowledge_then_reuses_it(client, fake_llm, monkeypatch):
    from app.models import LlmKnowledge

    s = get_settings()
    monkeypatch.setattr(s, "RESEARCH_ENABLED", True)
    monkeypatch.setattr(s, "LEARN_ENABLED", True)
    monkeypatch.setattr(s, "LEARN_DELAY_S", 0.01)
    fake_llm.responder = lambda n, p: RESEARCHED if n == "research" else USES_KNOWLEDGE
    d = (await client.post("/api/translate", json=tr_body("야르렁"))).json()["data"]
    names = [n for n, _ in fake_llm.prompts]
    assert names[:2] == ["research", "translate"]  # 말뭉치가 부족 → 먼저 조사, 그 결과를 근거로 번역
    assert "[표현] 야르렁" in fake_llm.prompts[0][1] and "AI 조사 뜻" in fake_llm.prompts[1][1]
    assert d["context_hint"].startswith("AI가 최신 정보로 조사한 뜻이에요(출처 1개)")
    assert d["meaning"] and d["confidence"] <= s.RESEARCH_CONF_MAX
    row = await _last_row()
    assert row.output["v2"]["basis"] == "지식DB" and row.output["v2"]["evidence"][0]["knowledge"]["fresh"] is True
    async with get_sessionmaker()() as db:
        k = (await db.execute(select(LlmKnowledge).where(LlmKnowledge.key == "야르렁"))).scalar_one()
        assert k.known and k.meaning.startswith("'야르렁") and k.sources[0]["url"].startswith("https://")
    # 두 번째 요청: 지식DB에서 바로 — research 호출 없음
    fake_llm.prompts.clear()
    d2 = (await client.post("/api/translate", json=tr_body("야르렁 일어나라"))).json()["data"]
    assert [n for n, _ in fake_llm.prompts] == ["translate"] and d2["context_hint"].startswith("AI가")
    # 조사 confidence ≥ 0.7 → 사전(ai_candidate)로 승격되는 즉시 학습 작업
    for _ in range(100):
        await asyncio.sleep(0.05)
        async with get_sessionmaker()() as db:
            job = (
                (
                    await db.execute(
                        select(Job)
                        .where(Job.kind == "draft_term", Job.payload["surface"].astext == "야르렁")
                        .order_by(Job.id.desc())
                    )
                )
                .scalars()
                .first()
            )
            if job is not None and job.status in ("done", "failed"):
                break
    assert job is not None and job.status == "done" and job.result.get("from") == "knowledge", job and (
        job.result,
        job.error,
    )


async def test_research_unknown_is_cached_and_honest(client, fake_llm, monkeypatch):
    from app.models import LlmKnowledge

    monkeypatch.setattr(get_settings(), "RESEARCH_ENABLED", True)
    fake_llm.responder = lambda n, p: {"known": False, "note": "오타 가능성: 뿌엥"} if n == "research" else UNKNOWN
    d = (await client.post("/api/translate", json=tr_body("짜마리타 뿌엥"))).json()["data"]
    assert d["meaning"] == "" and d["confidence"] <= get_settings().UNKNOWN_CONF_MAX
    assert "확인된 뜻 없음" in fake_llm.prompts[1][1]  # 조사 결과(없음)도 번역 프롬프트에 그대로
    async with get_sessionmaker()() as db:
        k = (await db.execute(select(LlmKnowledge).where(LlmKnowledge.key == "짜마리타뿌엥"))).scalar_one()
        assert k.known is False
    fake_llm.prompts.clear()
    await client.post("/api/translate", json=tr_body("짜마리타 뿌엥"))
    assert [n for n, _ in fake_llm.prompts] == ["translate"]  # TTL 안에는 다시 조사하지 않는다


async def test_candidate_term_is_not_unknown_even_if_llm_says_so(client, fake_llm):
    """학습으로 사전에 올라간 후보 표현(ai_candidate)을 LLM이 known=false로 답해도 '사전·말뭉치에 없는 말'이 아니다."""
    from app.models import Group, Sense, SlangTerm
    from app.services import lexicon_service

    async with get_sessionmaker()() as db:
        if (await db.execute(select(SlangTerm).where(SlangTerm.surface == "거제 야호"))).scalar_one_or_none() is None:
            g = (await db.execute(select(Group).where(Group.code == "gen20"))).scalar_one()
            t = SlangTerm(surface="거제 야호", variants=[], status="ai_candidate", source="corpus", lang="ko")
            db.add(t)
            await db.flush()
            db.add(Sense(term_id=t.id, group_id=g.id, meaning="별 뜻 없이 장난스럽게 외치는 밈 구호", register="농담"))
            await db.commit()
    lexicon_service.invalidate()
    fake_llm.responder = lambda n, p: {**UNKNOWN, "phrase": "거제 야호", "resolution": [], "known": False}
    d = (await client.post("/api/translate", json=tr_body("거제 야호"))).json()["data"]
    assert d["meaning"].startswith("별 뜻 없이") and "없는 말이에요" not in d["context_hint"]
    assert get_settings().UNKNOWN_CONF_MAX < d["confidence"] <= get_settings().CANDIDATE_CONF_MAX
    assert (await _last_row()).output["v2"]["basis"] == "사전"


async def test_low_confidence_knowledge_claim_without_evidence_is_unknown(client, fake_llm):
    """사용례 0·조사 없음·사전 없음인데 LLM이 '지식' 0.6으로 단언 → 심판 없이도 모름 (안전망)."""
    claim = [{"expr": "뿌엥", "meaning": "감동", "basis": "지식", "confidence": 0.6}]
    fake_llm.responder = lambda n, p: {**FABRICATED, "resolution": claim}
    d = (await client.post("/api/translate", json=tr_body("짜마리타 뿌엥 했음"))).json()["data"]
    assert d["meaning"] == "" and d["confidence"] <= get_settings().UNKNOWN_CONF_MAX
