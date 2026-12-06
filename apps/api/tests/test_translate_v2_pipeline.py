"""번역 v2 (ADR-008) 단계별 테스트.

sense 선택(다의어)·계획 우선순위·잔존 탐지·뜻 보존 게이트·템플릿 치환·칩·확신도 기록·피드백·context 호환.

임베딩은 fake(해시 벡터)라 '유사도 수치'가 아니라 경로·구조를 검증한다. LLM은 FakeLLM.
"""

import json
import logging

from sqlalchemy import select

from app.ai import verify
from app.ai.spotter import LexEntry, LexiconIndex, Span
from app.db import get_sessionmaker
from app.models import Equivalent, Group, TermCandidate, Translation
from app.services import lexicon_service, plan_service, sense_service
from app.settings import get_settings
from tests.conftest import tr_body

GOOD = {
    "phrase": "오늘 물이 제대로 올랐네, 아주 날아다녔어",
    "meaning": "실력이 최고조",
    "mood": "감탄",
    "register": "칭찬",
    "foreign": {},
    "context_hint": "가벼운 칭찬",
    "used_terms": ["물이 제대로 올랐네"],
    "key_terms": ["폼 미쳤다", "찢었음"],
}


class _Grab(logging.Handler):
    """pytest caplog은 세션 루프·다른 모듈 순서에 따라 비어 있을 수 있어 로거에 직접 붙여 받는다."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


async def _row(tid: str) -> Translation:
    async with get_sessionmaker()() as db:
        row = await db.get(Translation, int(tid.removeprefix("tr_")))
        assert row is not None
        return row


# ---------- ② Sense ----------


async def test_sense_polysemy_follows_source_group():
    """'나중에'는 20대(기약 없음)와 개발팀(백로그) 두 뜻 — 출발 집단으로 가른다. 탐지는 집단과 무관."""
    async with get_sessionmaker()() as db:
        index = await lexicon_service.get_index(db)
        spans = index.spot("아 그거 나중에 ㅋㅋ")
        assert [s.surface for s in spans] == ["나중에"]
        r20 = await sense_service.resolve(db, spans, ["gen20"])
        rdev = await sense_service.resolve(db, spans, ["org_dev"])
        r30 = await sense_service.resolve(db, spans, ["gen30"])  # 어느 쪽 주 집단도 아님 → 둘 다 0.4, 낮은 id
    assert r20[0].sense.group == "gen20" and rdev[0].sense.group == "org_dev"
    assert r20[0].alternatives and r20[0].score > r20[0].alternatives[0][1]
    assert r30 and r30[0].score < r20[0].score
    hit = r20[0].to_hit()
    assert hit.term == "나중에" and hit.group == "gen20" and hit.start == spans[0].start and hit.matched == ["나중에"]


def test_sense_group_share_uses_usage_when_present():
    c = sense_service.SenseCand(1, 1, "x", [], "verified", "ko", "gen20", "뜻", "중립", 0, usage={"gen30": 0.7})
    assert sense_service.group_share(c, ["gen30"]) == 0.7
    assert sense_service.group_share(c, ["gen20"]) == 0.8  # 주 사용 집단은 usage에 없어도 최소 0.8
    assert sense_service.group_share(c, ["gen50"]) == 0.0
    c.usage = {}
    assert sense_service.group_share(c, ["gen20"]) == 1.0 and sense_service.group_share(c, ["gen30"]) == 0.4


# ---------- ③ Plan ----------


async def test_plan_priority_verified_auto_lexicon_meaning():
    async with get_sessionmaker()() as db:
        index = await lexicon_service.get_index(db)
        spans = index.spot("폼 미쳤다")
        sense = (await sense_service.resolve(db, spans, ["gen20"]))[0].sense
        g30 = (await db.execute(select(Group).where(Group.code == "gen30"))).scalar_one()
        # gen30에는 시드 등가 표현이 없다 → auto 등급 하나를 넣어 순서를 본다
        eq = Equivalent(sense_id=sense.sense_id, target_group_id=g30.id, phrase="요즘 물 올랐네", verified_level="auto")
        db.add(eq)
        await db.commit()
        try:
            res = await sense_service.resolve(db, spans, ["gen20"])
            slots = await plan_service.build(db, res, ["gen50", "gen30"], set(), meaning_vecs={}, with_lexicon=True)
        finally:
            await db.delete(eq)
            await db.commit()
    sl = slots[0]
    g50 = sl.candidates["gen50"]
    assert [c.source for c in g50[:2]] == ["verified", "verified"] and g50[0].phrase == "물이 제대로 올랐네"
    assert g50[-1].source == "meaning" and g50[-1].phrase == "실력·상태가 최고조다"
    srcs = [c.source for c in sl.candidates["gen30"]]
    assert srcs[0] == "auto" and "lexicon" in srcs and srcs[-1] == "meaning"
    assert sl.best(["gen30"]).phrase == "요즘 물 올랐네"  # auto는 치환 가능
    assert all(
        not c.substitutable for c in sl.candidates["gen30"] if c.source == "lexicon"
    )  # 해시 벡터는 멀다 → 참고만
    line = sl.prompt_line({g.code: g for g in []}, ["gen50"], [])
    assert line.startswith("- [폼 미쳤다] 뜻: 실력·상태가 최고조다") and "물이 제대로 올랐네 / 물이 올랐다" in line


async def test_template_substitution_two_spans_and_conjugation(client, fake_llm):
    """⑧ 템플릿 치환: span만 바꿔 끼우고 나머지는 둔다. 두 span의 등가 표현은 글자가 덜 겹치는 쪽."""
    fake_llm.enabled = False
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    # 등가 표현이 문장형('…올랐네')이라 끼워 넣지 않고 고른 표현만 잇는다 (글자가 덜 겹치는 쪽: '아주 날아다녔어')
    assert d["phrase"] == "물이 제대로 올랐네, 아주 날아다녔어" and d["answered_by"] == "fallback"
    assert [s["term"] for s in d["sources"]] == ["폼 미쳤다", "찢었다"]
    row = await _row(d["id"])  # 기록: 원문 미저장이면 치환한 상대 표현만, template 표시
    assert row.output["phrase"] == "물이 제대로 올랐네, 아주 날아다녔어" and row.output["v2"]["template"] is True
    assert "template_phrases" not in row.output
    d = (await client.post("/api/translate", json=tr_body("김 대리님 요즘 폼 미쳤던데요"))).json()["data"]
    assert d["phrase"] == "물이 제대로 올랐네"  # 활용형 span도 같은 sense로 — 문장형이라 표현만
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다", tgt=["lang_en_genz"]))).json()["data"]
    assert d["phrase"] == "he's cooking" and d["answered_by"] == "dict"


def _slot(text: str, surface: str, group: str, eq: dict[str, list[str]], meaning: str = "뜻") -> plan_service.Slot:
    """DB 없이 템플릿 치환을 시험하기 위한 슬롯: text 속 surface 자리 = span."""
    start = text.index(surface)
    sp = Span(start, start + len(surface), surface, 1, surface, "surface", 1.0)
    cand = sense_service.SenseCand(1, 1, surface, [], "seed", "ko", group, meaning, "중립", 0)
    slot = plan_service.Slot(sense_service.Resolved(sp, cand, 0.9))
    for g, ps in eq.items():
        if g.startswith("lang_"):
            slot.foreign[g] = ps
        else:
            slot.candidates[g] = [plan_service.PlanCand(p, "verified", 1.0) for p in ps]
    return slot


def test_template_fragment_vs_sentence_and_dedupe():
    build = plan_service.build_from_spans
    # 문장형 등가 표현 → 끼워 넣지 않고 표현만 ('점심 뭐 먹을까? 좀 해줘 배고파 죽겠음' 방지)
    t = "점메추 좀 해줘 배고파 죽겠음"
    out = build(t, [_slot(t, "점메추", "gen20", {"gen50": ["점심 뭐 먹을까?"]})], ["gen50"], set())
    assert out["phrase"] == "점심 뭐 먹을까?" and out["template_phrases"] == ["점심 뭐 먹을까?"]
    t = "회식 2차는 저는 괜찮아요 ㅎㅎ"
    out = build(t, [_slot(t, "괜찮아요", "gen20", {"gen50": ["아이고 됐어, 마음만 받을게"]})], ["gen50"], set())
    assert out["phrase"] == "아이고 됐어, 마음만 받을게"
    # 조각형 → 자리에 끼우고 나머지는 둔다; 인접 중복 어절 제거
    t = "결제 모듈 또 터졌어요 지금"
    out = build(t, [_slot(t, "터졌어요", "org_dev", {"org_sales": ["먹통"]})], ["org_sales"], set())
    assert out["phrase"] == "결제 모듈 또 먹통 지금"
    out = build(t, [_slot(t, "터졌어요", "org_dev", {"org_sales": ["먹통 지금"]})], ["org_sales"], set())
    assert out["phrase"] == "결제 모듈 또 먹통 지금"  # 인접 중복 '지금 지금' → 하나로
    # 치환할 것이 없으면 빈 phrase (원문 반환 금지)
    out = build(t, [_slot(t, "터졌어요", "org_dev", {})], ["org_sales"], set())
    assert out["phrase"] == "" and out["template_phrases"] == []
    assert plan_service.is_sentence_like("물이 올랐네", 4, 10) and not plan_service.is_sentence_like("먹통", 4, 10)
    assert plan_service.is_sentence_like("지금 서비스 접속 불가", 4, 6) and not plan_service.is_sentence_like(
        "지금 서비스 접속 불가", 4, 20
    )


def test_template_foreign_only_prefers_meaningful_equivalent():
    build = plan_service.build_from_spans
    t = "이 떡볶이 리얼 존맛"
    out = build(
        t, [_slot(t, "리얼", "gen20", {"lang_en_genz": ["fr", "for real"]})], ["lang_en_genz"], {"lang_en_genz"}
    )
    assert out["phrase"] == "for real" and out["foreign"] == {}
    out = build(t, [_slot(t, "리얼", "gen20", {"lang_en_genz": ["fr"]})], ["lang_en_genz"], {"lang_en_genz"})
    assert out["phrase"] == ""  # 추임새 하나뿐이고 span이 문장 일부 → 비움
    t = "킹정 ㅋㅋ"
    out = build(t, [_slot(t, "킹정", "gen20", {"lang_en_genz": ["facts"]})], ["lang_en_genz"], {"lang_en_genz"})
    assert out["phrase"] == "facts"  # span이 문장 대부분이면 한 단어도 허용


async def test_sense_tie_prefers_primary_group_and_same_group_is_noop():
    """채굴 usage가 두 sense에 같은 값을 줘도 주 사용 집단 sense가 이긴다 ('나중에'→'손절각' 재발 방지)."""
    mk = lambda sid, grp: sense_service.SenseCand(  # noqa: E731
        sid, 1, "나중에", [], "seed", "ko", grp, "뜻", "중립", 0, usage={"gen20": 0.5, "org_dev": 0.5}
    )
    sp = Span(0, 3, "나중에", 1, "나중에", "surface", 1.0)
    cands = {1: [mk(3, "gen20"), mk(52, "org_dev")]}
    assert sense_service.select([sp], cands, ["org_dev"], None)[0].sense.group == "org_dev"
    assert sense_service.select([sp], cands, ["gen20"], None)[0].sense.group == "gen20"
    async with get_sessionmaker()() as db:
        index = await lexicon_service.get_index(db)
        text = "그거 나중에 보자"
        spans = index.spot(text)
        res = await sense_service.resolve(db, spans, ["org_dev"])
        assert res[0].sense.group == "org_dev"
        slots = await plan_service.build(db, res, ["gen20"], set(), with_lexicon=True)
        out = plan_service.build_from_spans(text, slots, ["gen20"], set())
        assert out["phrase"] == "이번엔 패스, 다음 스프린트 ㄱㄱ"  # 시드 53행 eq_gen20, 렉시콘 kNN은 치환에 안 쓴다
        assert all(not c.substitutable for sl in slots for c in sl.candidates["gen20"] if c.source == "lexicon")
        # 이미 상대 집단의 말(gen20 → gen20)이면 그대로: 바꿀 것이 없어 phrase 빈 문자열
        res20 = await sense_service.resolve(db, spans, ["gen20"])
        slots20 = await plan_service.build(db, res20, ["gen20"], set(), with_lexicon=False)
        assert slots20[0].candidates["gen20"][0].source == "same"
        assert plan_service.build_from_spans(text, slots20, ["gen20"], set())["phrase"] == ""


def test_spot_langs_follow_groups_and_filter_english_lexicon(monkeypatch):
    """한국어끼리면 {'ko'}만, 영어 집단이 끼면 'en'도 — 입력 탐지·출력 재탐지 모두 같은 langs."""
    from app.models import Group

    groups = {
        "gen20": Group(code="gen20", axis="gen"),
        "gen50": Group(code="gen50", axis="gen"),
        "lang_en_genz": Group(code="lang_en_genz", axis="lang"),
        "lang_ja": Group(code="lang_ja", axis="lang"),
    }
    assert lexicon_service.spot_langs(groups, ["gen20", "gen50"]) == {"ko"}
    assert lexicon_service.spot_langs(groups, ["gen20", "lang_en_genz"]) == {"ko", "en"}
    assert lexicon_service.spot_langs(groups, ["lang_ja", "gen20", "lang_en_genz"]) == {"ko", "en", "ja"}
    idx = LexiconIndex(
        [
            LexEntry(1, "free", (), status="verified", lang="en", usage={"lang_en_genz": 0.9}),
            LexEntry(2, "폼 미쳤다", (), status="seed", usage={"gen20": 0.9}),
        ]
    )
    ko = verify.VerifyContext("x", [], ["gen50"], ["gen50"], set(), {}, {"ko"})
    assert verify.leftover_terms("free 티켓 받고 폼 미쳤다", ko, idx) == ["폼 미쳤다"]  # 영어 표제어는 꺼짐
    en = verify.VerifyContext("x", [], [], ["lang_en_genz"], {"lang_en_genz"}, {}, {"ko", "en"})
    # 영어가 목표면 영어 표제어는 번역 결과 그 자체 — 한국어 Slang만 잔존
    # (평가: "he's cooking"이 잔존으로 떨어지던 문제)
    assert verify.leftover_terms("free 티켓 받고 폼 미쳤다", en, idx) == ["폼 미쳤다"]


async def test_prepare_passes_langs_to_spot(client, fake_llm, monkeypatch):
    seen: list[set[str] | None] = []
    orig = LexiconIndex.spot

    def spy(self, text, **kw):
        seen.append(set(kw["langs"]) if kw.get("langs") else None)
        return orig(self, text, **kw)

    monkeypatch.setattr(LexiconIndex, "spot", spy)
    fake_llm.responder = lambda n, p: GOOD
    await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))
    assert seen and all(s == {"ko"} for s in seen)  # 입력 탐지 + 검증의 출력 재탐지
    seen.clear()
    await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음", tgt=["gen50", "lang_en_genz"]))
    assert seen and all(s == {"ko", "en"} for s in seen)


# ---------- ⑥ Verify ----------


def test_leftover_detection_rules():
    idx = LexiconIndex(
        [
            LexEntry(1, "폼 미쳤다", ("폼미쳤다",), status="seed", usage={"gen20": 0.9}),
            LexEntry(2, "물이 올랐다", (), status="seed", usage={"gen50": 0.8}),
            LexEntry(3, "다음에", (), status="seed"),  # usage 없음 → sense 집단으로 판정
            LexEntry(4, "킹받네", (), status="seed", usage={"gen20": 0.9}),
        ]
    )
    ctx = verify.VerifyContext("x", [], ["gen50"], ["gen50"], set(), {3: {"gen50"}})
    assert verify.leftover_terms("오늘 폼 미쳤다 물이 올랐다 다음에 봐", ctx, idx) == ["폼 미쳤다"]
    ctx2 = verify.VerifyContext("x", [], ["gen50"], ["gen50"], set(), {3: {"gen20"}})
    assert verify.leftover_terms("다음에 봐 킹받네", ctx2, idx) == ["다음에", "킹받네"]
    ctx3 = verify.VerifyContext("x", [], [], ["lang_en_genz"], {"lang_en_genz"})  # 외국어만 목표 → 한국어 Slang 전부
    assert verify.leftover_terms("물이 올랐다", ctx3, idx) == ["물이 올랐다"]


async def test_leftover_source_slang_triggers_regeneration(client, fake_llm):
    """출력에 출발 집단 전용 표현('레전드', gen20)이 남으면 피드백을 붙여 1회 재생성."""
    answers = iter([{**GOOD, "phrase": "오늘 완전 레전드였어"}, GOOD])
    fake_llm.responder = lambda n, p: next(answers)
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert fake_llm.calls == 2 and d["phrase"] == GOOD["phrase"] and d["gloss_regenerated"] is True
    name, retry = fake_llm.prompts[1]
    assert name == "translate_retry" and "레전드" in retry and "그대로 남았습니다" in retry
    row = await _row(d["id"])
    assert row.output["v2"]["verify"]["passed"] is True and row.output["v2"]["verify"]["slot_used"] is True


async def test_meaning_preservation_gate(client, fake_llm, monkeypatch):
    """뜻 보존 코사인이 하한 미만이면 실패 → 재생성 → 그래도 실패면 템플릿 치환. 하한 0이면 검사하지 않는다."""
    fake_llm.responder = lambda n, p: GOOD
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert d["answered_by"] == "llm" and fake_llm.calls == 1
    monkeypatch.setattr(get_settings(), "VERIFY_MEANING_COS", 0.99)
    fake_llm.calls = 0
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert fake_llm.calls == 2 and d["answered_by"] == "fallback" and d["gloss_regenerated"] is True
    assert d["phrase"] == "물이 제대로 올랐네, 아주 날아다녔어"
    row = await _row(d["id"])
    v = row.output["v2"]["verify"]
    assert (
        v["meaning_cos"] is not None and "meaning" in fake_llm.prompts[1][1] or "벗어났습니다" in fake_llm.prompts[1][1]
    )


async def test_template_only_if_better_keeps_llm_output(client, fake_llm, monkeypatch):
    """TEMPLATE_ONLY_IF_BETTER: LLM 출력이 검증에 떨어져도 템플릿이 더 나쁘면(뜻풀이) LLM 출력을 낸다.

    끄면 예전처럼 템플릿.
    """
    from app.services import translate_service as ts

    orig = ts._template
    monkeypatch.setattr(
        ts, "_template", lambda prep: {**orig(prep), "phrase": "'폼 미쳤다'는 실력이 최고라는 뜻이에요"}
    )
    monkeypatch.setattr(get_settings(), "VERIFY_MEANING_COS", 0.99)  # LLM 출력은 뜻 보존에서 떨어진다
    fake_llm.responder = lambda n, p: GOOD
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert d["answered_by"] == "fallback" and "뜻이에요" in d["phrase"]  # 기본값(false): 예전 동작
    monkeypatch.setattr(get_settings(), "TEMPLATE_ONLY_IF_BETTER", True)
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert d["answered_by"] == "llm" and d["phrase"] == GOOD["phrase"]


def test_template_glosses_detects_meaning_substitution():
    """상대 집단 표현이 없어 뜻(meaning)을 끼워 넣는 슬롯이 있으면 True — Claude 출력 대신 내보내지 않는다."""
    from types import SimpleNamespace

    from app.ai.spotter import Span
    from app.services import translate_service as ts
    from app.services.plan_service import PlanCand, Slot
    from app.services.sense_service import Resolved, SenseCand

    sense = SenseCand(1, 1, "존버", [], "verified", "ko", "gen20", "참고 견디다", "중립", 0)
    span = Span(0, 2, "존버", 1, "존버", "surface", 1.0)
    meaning_only = Slot(Resolved(span, sense, 0.9), {"gen50": [PlanCand("참고 견디다", "meaning", 0.3)]})
    with_eq = Slot(Resolved(span, sense, 0.9), {"gen50": [PlanCand("버텨 보는 거지", "verified", 1.0)]})
    prep = SimpleNamespace(kor_tgts=["gen50"], exact=None, slots=[with_eq, meaning_only])
    assert ts._template_glosses(prep) is True
    prep.slots = [with_eq]
    assert ts._template_glosses(prep) is False
    prep.kor_tgts = []  # 외국어만 목표면 해당 없음
    prep.slots = [meaning_only]
    assert ts._template_glosses(prep) is False


async def test_llm_ignored_terms_drop_wrong_slot_from_verify_and_sources(client, fake_llm, monkeypatch):
    """탐지가 틀린 슬롯을 LLM이 ignored_terms로 돌려주면 검증(뜻·잔존)과 근거 칩에서 빠진다. 기록에는 표제어만."""
    monkeypatch.setattr(get_settings(), "TEMPLATE_ONLY_IF_BETTER", True)
    # '찢었음'을 일반어로 본 출력: 남겨 둬도 잔존이 아니고, 뜻 보존 기준에서도 빠진다
    fake_llm.responder = lambda n, p: {**GOOD, "phrase": "오늘 물이 제대로 올랐네, 찢었음", "ignored_terms": ["찢었음"]}
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert d["answered_by"] == "llm" and fake_llm.calls == 1  # 재생성 없음
    assert [s["term"] for s in d["sources"]] == ["폼 미쳤다"]
    row = await _row(d["id"])
    assert row.output["ignored_terms"] == ["찢었다"] and row.output["v2"]["verify"]["leftover"] == []
    assert "ignored_terms" in fake_llm.prompts[0][1]  # 프롬프트가 출력 필드를 알려 준다


async def test_multiple_candidates_pick_passing_one(client, fake_llm, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRANSLATE_CANDIDATES", 2)
    answers = iter([{**GOOD, "phrase": "'폼 미쳤다'는 실력이 최고라는 뜻이에요"}, GOOD])
    fake_llm.responder = lambda n, p: next(answers)
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert fake_llm.calls == 2 and d["phrase"] == GOOD["phrase"]
    assert d["gloss_regenerated"] is False and d["answered_by"] == "llm"


# ---------- ⑤ 프롬프트 (슬롯 계획·칩·증거) ----------


async def test_prompt_has_slot_plan_chips_and_evidence(client, fake_llm):
    fake_llm.responder = lambda n, p: GOOD
    body = {**tr_body("폼 미쳤다 오늘 찢었음"), "relation": "부하→상사", "situation": "회의", "mood": "진지"}
    d = (await client.post("/api/translate", json=body)).json()["data"]
    prompt = fake_llm.prompts[0][1]
    assert "[상황]\n관계: 부하→상사 · 상황: 회의 · 분위기: 진지" in prompt
    assert "[슬롯 계획]" in prompt and "- [폼 미쳤다] 뜻: 실력·상태가 최고조다" in prompt
    assert "50대+ 표현 후보: 물이 제대로 올랐네 / 물이 올랐다" in prompt or "표현 후보: 물이 제대로 올랐네" in prompt
    assert "- [찢었음] 뜻: 압도적으로 잘했다" in prompt
    assert "[출발 표현 증거]" in prompt and "\n- [폼 미쳤다] " in prompt  # 말뭉치 증거(sense_evidence) 또는 시드 예문
    assert "[상대 집단 예문]\n- (" in prompt
    row = await _row(d["id"])
    assert "부하→상사" not in json.dumps(row.output, ensure_ascii=False)  # 칩은 프롬프트에만, 저장하지 않는다
    body = tr_body("폼 미쳤다 오늘 찢었음")
    await client.post("/api/translate", json=body)
    assert "[상황]\n(미지정)" in fake_llm.prompts[-1][1]


# ---------- ⑦ 기록 ----------


async def test_v2_breakdown_stored_without_original(client, fake_llm):
    fake_llm.responder = lambda n, p: GOOD
    secret = "폼 미쳤다 비밀회의 오늘 찢었음"
    grab, logger = _Grab(), logging.getLogger("alss.translate")
    logger.addHandler(grab)
    was_disabled, logger.disabled = logger.disabled, False  # 다른 테스트가 루트 레벨·로거 상태를 바꿔 둘 수 있다
    was_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        d = (await client.post("/api/translate", json=tr_body(secret))).json()["data"]
    finally:
        logger.removeHandler(grab)
        logger.disabled = was_disabled
        logger.setLevel(was_level)
    logline = "\n".join(grab.lines)
    row = await _row(d["id"])
    v2 = row.output["v2"]
    assert set(v2["confidence"]) == {"resolve", "verify", "evidence", "gloss", "value"}
    assert v2["confidence"]["value"] == d["confidence"] == row.confidence
    assert [s["surface"] for s in v2["spans"]] == ["폼 미쳤다", "찢었다"] and all("text" not in s for s in v2["spans"])
    assert all(set(s) >= {"start", "end", "sense_id", "score", "group"} for s in v2["spans"])
    assert [p["surface"] for p in v2["plan"]] == ["폼 미쳤다", "찢었다"]
    assert "비밀회의" not in json.dumps(row.output, ensure_ascii=False) and "비밀회의" not in logline
    assert {"spot_ms", "plan_ms", "rag_ms", "verify_ms"} <= set(v2["timings"])
    assert '"event": "translate"' in logline and "spot_ms" in logline and "verify_ms" in logline
    # 사전 경로(정확 일치): 검증 항 1.0, 증거 항 0 (RAG 생략)
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다"))).json()["data"]
    c = (await _row(d["id"])).output["v2"]["confidence"]
    assert d["answered_by"] == "dict" and c["verify"] == 1.0 and c["evidence"] == 0.0
    v2 = (await _row(d["id"])).output["v2"]
    assert c["resolve"] == v2["spans"][0]["score"] > 0.5  # span 하나 → 해결 항 = 그 sense 점수
    # 원문 저장을 켜면 span의 원문 조각도 남는다
    await client.patch("/api/me/settings", json={"save_original": True})
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    assert (await _row(d["id"])).output["v2"]["spans"][0]["text"] == "폼 미쳤다" and d["answered_by"] == "llm"
    fake_llm.enabled = False  # 원문 저장이 켜져 있으면 템플릿 전체 문장을 그대로 기록
    d = (await client.post("/api/translate", json=tr_body("폼 미쳤다 오늘 찢었음"))).json()["data"]
    row = await _row(d["id"])
    assert row.output["phrase"] == "물이 제대로 올랐네, 아주 날아다녔어" and row.output["v2"]["template"] is True


# ---------- ⑧ 피드백 ----------


async def test_unresolved_key_terms_feed_term_candidates(client, fake_llm):
    unknown = "쩌리짱쩔"  # 시드·채굴 테스트 어디에도 없는 표현
    fake_llm.responder = lambda n, p: {**GOOD, "key_terms": ["폼 미쳤다", unknown]}
    for _ in range(2):
        r = await client.post("/api/translate", json=tr_body(f"폼 미쳤다 오늘 {unknown} 당했음"))
        assert r.status_code == 200
    async with get_sessionmaker()() as db:
        row = (await db.execute(select(TermCandidate).where(TermCandidate.surface == unknown))).scalar_one()
        assert row.freq == 2 and row.freq_by_source["user_key_terms"] == 2 and row.status == "new"
        known = await db.execute(select(TermCandidate).where(TermCandidate.surface == "폼 미쳤다"))
        assert known.scalar_one_or_none() is None  # 스포터가 찾은 표현은 후보로 쌓지 않는다


# ---------- context_service 호환 ----------


async def test_context_compat_hits_each_group_sense():
    async with get_sessionmaker()() as db:
        index = await lexicon_service.get_index(db)
        hits = await sense_service.hits_for_groups(db, index, "검토해 보겠습니다.", ["org_dev", "org_plan"])
    assert sorted(h.group for h in hits) == ["org_dev", "org_plan"] and {h.polarity for h in hits} == {-1, 1}
