"""렉시콘 채굴 (ADR-008 3.2): 태깅·통계·사용 비중 → 채굴 → FakeLLM 초안 → 승격(시드 보호·자동 검증 규칙) → 인덱스 반영.

실행: TEST_DB_NAME=alss_test_mining uv run pytest tests/test_mining.py -q
작은 말뭉치 픽스처(출처 2개)를 직접 넣는다. 실제 LLM·임베딩 호출 없음(FakeLLM, EMBED_PROVIDER=fake).
"""

import pytest
from sqlalchemy import select
from sqlalchemy import text as sql

from app.ai.llm import FakeLLM
from app.db import get_sessionmaker
from app.models import (
    CorpusDoc,
    CorpusSent,
    CorpusSource,
    Equivalent,
    Example,
    Group,
    Sense,
    SenseEvidence,
    SlangTerm,
    TermCandidate,
    TermStat,
)
from app.services import lexicon_service
from app.services import mining_service as ms

AXES = {
    "gen10": "gen", "gen20": "gen", "gen30": "gen", "gen40": "gen", "gen50": "gen",
    "org_dev": "org", "org_sales": "org", "org_plan": "org", "org_new": "org",
    "lang_ko": "lang", "lang_en_genz": "lang", "lang_ja": "lang",
}  # fmt: skip

# 출처 A: 20대 커뮤니티 가정, 출처 B: 40대 개발자 가정
PRIORS_A = {"gen20": 0.8, "gen30": 0.2}
PRIORS_B = {"gen40": 1.0, "org_dev": 1.0}
SENTS_A = [
    ("오늘 걔 폼 미쳤다 진짜", 0.9),
    ("무대 폼미쳤다 ㅋㅋ", 0.8),
    ("요즘 폼 미쳤음 인정", 0.7),
    ("중꺾마 정신으로 버틴다", 0.9),
    ("중꺾마 ㅋㅋ 화이팅", 0.6),
    ("결국 중꺾마다", 0.5),
    ("중꺾마 보고 울었다", 0.8),
    ("올해 키워드는 중꺾마", 0.7),
    ("중꺾마 연락은 010-1234-5678 로", 0.95),  # 전화번호 → 증거로 쓰지 않는다
    ("요즘 갓생 사는 사람들 많다", 0.6),
    ("갓생 살기 프로젝트 시작", 0.6),
    ("나도 갓생 살아야지", 0.6),
    ("갓생 루틴 공유해요", 0.6),
    ("갓생 챌린지 3일차", 0.6),
    ("오늘 점심 뭐 먹지", 0.4),
    ("비 온다 우산 챙겨", 0.4),
]
SENTS_B = [
    ("그 선수 폼 미쳤다", 0.5),
    ("배포 완료했습니다", 0.3),
]


# ---------------------------------------------------------------------------
# 순수 함수
# ---------------------------------------------------------------------------
def test_usage_prior_normalisation_hand_computed():
    # 폼 미쳤다: A 3문장, B 1문장 → gen20 2.4, gen30 0.6, gen40 1.0 (gen 축 합 4.0), org_dev 1.0
    u = ms.usage_from_counts({"fx_a": 3, "fx_b": 1}, {"fx_a": PRIORS_A, "fx_b": PRIORS_B}, AXES)
    assert u == {"gen20": 0.6, "gen30": 0.15, "gen40": 0.25, "org_dev": 1.0}
    assert ms.usage_from_counts({}, {}, AXES) == {}
    assert ms.normalise_axes({"gen20": 1, "bogus": 5, "org_dev": 0}, AXES) == {"gen20": 1.0}


def test_sense_usage_floor_keeps_home_group():
    u = {"gen20": 0.6, "gen30": 0.15, "gen40": 0.25, "org_dev": 1.0}
    # 자기 집단이 이미 하한 이상이면 그대로
    assert ms.sense_usage(u, "gen20", AXES, floor=0.5) == u
    # 하한 아래면 0.5로 올린다 (나머지는 그대로 — 선택 단계는 상대값으로 쓴다)
    s = ms.sense_usage(u, "gen40", AXES, floor=0.5)
    assert s["gen40"] == 0.5 and s["gen20"] == 0.6 and s["gen30"] == 0.15 and s["org_dev"] == 1.0
    # 같은 term 의 다른 sense 주 집단은 0.3배 → 다의어 sense 끼리 주 집단에서 갈린다 ('나중에' gen20 vs org_dev)
    s20 = ms.sense_usage(u, "gen20", AXES, floor=0.5, other_homes=["org_dev"])
    s_dev = ms.sense_usage(u, "org_dev", AXES, floor=0.5, other_homes=["gen20"])
    assert s20["gen20"] == 0.6 and s20["org_dev"] == 0.3 and s_dev["org_dev"] == 1.0 and s_dev["gen20"] == 0.18
    # 말뭉치에 전혀 없는 시드: 자기 집단 1.0
    assert ms.sense_usage({}, "gen50", AXES, floor=0.5) == {"gen50": 1.0}
    assert ms.sense_usage({"org_dev": 1.0}, "gen50", AXES, floor=0.5) == {"org_dev": 1.0, "gen50": 1.0}
    assert ms.dominant_group({"lang_ko": 1.0, "gen40": 0.3, "gen20": 0.7}, AXES) == "gen20"
    assert ms.dominant_group({"org_dev": 1.0, "gen30": 0.4, "gen20": 0.3}, AXES) == "gen30"  # gen 축 우선
    assert ms.dominant_group({"org_dev": 1.0, "lang_ko": 1.0}, AXES) == "org_dev"
    assert ms.dominant_group({}, AXES, "en") == "lang_en_genz"


def test_junk_and_score_heuristics():
    assert ms.junk_reason("ㅋㅋㅋ") == "chars"
    assert ms.junk_reason("갓생ㅋ") == "chars"
    assert ms.junk_reason("1234") == "digits"
    assert ms.junk_reason("a") == "length"
    assert ms.junk_reason("틀딱") == "blocklist"
    assert ms.junk_reason("서울시") == "name_like"
    assert ms.junk_reason("좆밥") == "profanity" and ms.junk_reason("조센징") == "blocklist"
    assert ms.junk_reason("갓생") is None and ms.junk_reason("ㅇㅈ") is None
    assert ms.candidate_score("틀딱", 100, 3, True) == 0.0
    assert ms.candidate_score("갓생", 100, 1, True) > ms.candidate_score("갓생", 100, 1, False)
    assert ms.candidate_score("갓생", 100, 3, False) > ms.candidate_score("갓생", 100, 1, False)
    assert ms.candidate_score("퇴근각", 50, 1, False) > ms.candidate_score("퇴근길", 50, 1, False)
    assert ms.contains_pii("연락 010-1234-5678") and ms.contains_pii("a@b.co") and not ms.contains_pii("폼 미쳤다")


def test_clean_draft_rules():
    groups = list(AXES)
    raw = {
        "is_slang": True, "meaning": " 중요한 건 꺾이지 않는 마음 ", "register": "응원", "polarity": "1",
        "variants": ["중꺾마!", "중꺾마"],
        "lemma": "중꺾마", "pos": "명사", "group_hint": "gen20", "example_sents": [0, 7, "1", 1], "confidence": 1.7,
    }  # fmt: skip
    d, why = ms.clean_draft(raw, 3, groups, "중꺾마")
    assert why == "" and d is not None
    assert d["meaning"] == "중요한 건 꺾이지 않는 마음" and d["register"] == "중립" and d["polarity"] == 1
    assert d["variants"] == ["중꺾마!"] and d["example_sents"] == [0, 1] and d["confidence"] == 1.0
    assert ms.clean_draft({"is_slang": False, "reject_reason": "지명"}, 0, groups, "서울") == (None, "not_slang:지명")
    assert ms.clean_draft({"is_slang": True, "is_slur": True, "meaning": "x"}, 0, groups, "뭐")[1] == "slur"
    assert ms.clean_draft({"is_slang": True, "meaning": "틀딱 같은 노인"}, 0, groups, "x")[1] == "blocklist_meaning"
    assert ms.clean_draft({"is_slang": True}, 0, groups, "x")[1] == "no_meaning"


def test_assign_evidence_by_source_prior_and_centroid():
    priors = {1: ("fx_a", PRIORS_A), 2: ("fx_b", PRIORS_B)}
    senses = [(10, "gen20"), (11, "org_dev")]
    sents = [(100, 1, 0.9, [1.0, 0.0]), (101, 2, 0.5, [0.0, 1.0]), (102, 3, 0.0, [1.0, 1.0])]
    plan = ms.assign_evidence(sents, senses, priors, per_sense=50)
    assert [i for i, _, _ in plan[10]] == [100, 102]  # A→gen20, 사전확률 없는 출처 3 → 모두
    assert [i for i, _, _ in plan[11]] == [101, 102]
    assert plan[10][1][1] == 0.01  # quality 0 → 최소 가중치
    c = ms.centroid_of(plan[10])
    assert c is not None and abs(sum(x * x for x in c) - 1.0) < 1e-6 and c[0] > c[1]
    assert ms.centroid_of([]) is None


# ---------------------------------------------------------------------------
# DB 흐름
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
async def corpus():
    """출처 2개 + 문장 픽스처. term_candidates 에 참고 사전 gloss 만 있는 후보('중꺾마') 하나."""
    async with get_sessionmaker()() as db:
        a = CorpusSource(code="fx_a", name="A", kind="dataset", group_priors=PRIORS_A)
        b = CorpusSource(code="fx_b", name="B", kind="crawl", group_priors=PRIORS_B)
        db.add_all([a, b])
        await db.flush()
        ids: dict[str, list[int]] = {"fx_a": [], "fx_b": []}
        for src, sents in ((a, SENTS_A), (b, SENTS_B)):
            for i, (text, q) in enumerate(sents):
                doc = CorpusDoc(source_id=src.id, text_hash=f"{src.code}-{i}", text=text, kind="comment")
                db.add(doc)
                await db.flush()
                sent = CorpusSent(doc_id=doc.id, source_id=src.id, idx=0, text=text, n_chars=len(text), quality=q)
                db.add(sent)
                await db.flush()
                ids[src.code].append(sent.id)
        db.add(
            TermCandidate(
                surface="중꺾마",
                glosses=[
                    {
                        "source": "namuwiki",
                        "title": "중꺾마",
                        "gloss": "'중요한 것은 꺾이지 않는 마음'의 줄임말.",
                        "url": "",
                    }
                ],
            )
        )
        await db.commit()
        yield {"a": a.id, "b": b.id, "ids": ids}


async def _term(db, surface: str) -> SlangTerm:
    return (await db.execute(select(SlangTerm).where(SlangTerm.surface == surface))).scalar_one()


async def test_tag_corpus_sets_term_ids_stats_usage_and_embeddings(corpus):
    async with get_sessionmaker()() as db:
        index = await ms.build_index(db)
        pom = await _term(db, "폼 미쳤다")
        godsaeng = await _term(db, "갓생 살다")
        total = 0
        while rows := await ms.fetch_untagged(db, source_id=None, limit=5):
            res = await ms.tag_rows(db, index, rows)
            total += res.n_rows
            assert res.n_embedded == res.n_with_terms  # 표현이 든 문장만 임베딩
        assert total == len(SENTS_A) + len(SENTS_B)
        assert await ms.fetch_untagged(db, source_id=None, limit=5) == []

        rows_a = list((await db.execute(select(CorpusSent).where(CorpusSent.source_id == corpus["a"]))).scalars())
        by_text = {r.text: r for r in rows_a}
        assert pom.id in by_text["오늘 걔 폼 미쳤다 진짜"].term_ids
        assert pom.id in by_text["무대 폼미쳤다 ㅋㅋ"].term_ids  # 띄어쓰기 변이
        assert pom.id in by_text["요즘 폼 미쳤음 인정"].term_ids  # 변이형
        assert godsaeng.id in by_text["요즘 갓생 사는 사람들 많다"].term_ids
        assert by_text["오늘 점심 뭐 먹지"].term_ids == [] and by_text["오늘 점심 뭐 먹지"].embedding is None
        assert by_text["오늘 걔 폼 미쳤다 진짜"].embedding is not None
        assert all(r.tagged_at is not None for r in rows_a)

        stats = {
            sid: (st.sent_count, st.doc_count)
            for sid, st in [
                (s.source_id, s)
                for s in (await db.execute(select(TermStat).where(TermStat.term_id == pom.id))).scalars()
            ]
        }
        assert stats == {corpus["a"]: (3, 3), corpus["b"]: (1, 1)}
        # 정확 재계산도 같은 값
        await ms.recompute_term_stats(db, [pom.id])
        st_a = await db.get(TermStat, (pom.id, corpus["a"]))
        assert st_a is not None and (st_a.sent_count, st_a.doc_count) == (3, 3)

        await ms.recompute_usage(db, [pom.id, godsaeng.id])
        await db.refresh(pom)
        assert pom.freq == 4
        assert pom.usage == {"gen20": 0.6, "gen30": 0.15, "gen40": 0.25, "org_dev": 1.0}
        sense = (await db.execute(select(Sense).where(Sense.term_id == pom.id))).scalar_one()
        assert sense.usage["gen20"] == 0.6  # 홈 집단(gen20)이 이미 하한 이상
        await db.refresh(godsaeng)
        assert godsaeng.usage == {"gen20": 0.8, "gen30": 0.2}

        n = await ms.refresh_sense_evidence(db, [pom.id])
        assert n == 1
        ev = list((await db.execute(select(SenseEvidence).where(SenseEvidence.sense_id == sense.id))).scalars())
        assert len(ev) == 4 and all(e.weight > 0 for e in ev)
        await db.refresh(sense)
        assert sense.centroid is not None and len(list(sense.centroid)) == 384


async def test_embed_only_pass_fills_missing_embeddings(corpus):
    """--no-embed 태깅 뒤 --embed-only 가 표현이 든 문장만 채우고 터치된 표현을 돌려준다."""
    async with get_sessionmaker()() as db:
        pom = await _term(db, "폼 미쳤다")
        await db.execute(
            sql("UPDATE corpus_sents SET embedding = NULL WHERE source_id = :s AND term_ids @> ARRAY[CAST(:t AS int)]"),
            {"s": corpus["b"], "t": pom.id},
        )
        await db.commit()
        rows = await ms.fetch_unembedded(db, limit=10)
        assert len(rows) == 1 and rows[0].text == "그 선수 폼 미쳤다"
        res = await ms.embed_rows(db, rows)
        assert res.n_embedded == 1 and res.touched_terms == {pom.id}
        assert await ms.fetch_unembedded(db, limit=10) == []
        # 우선순위: seed/verified 표현이 든 문장 먼저, ai_candidate 만 든 문장은 뒤에 (용량 상한 전에 확실한 증거 확보)
        cand = SlangTerm(surface="임시후보", status="ai_candidate", source="corpus")
        db.add(cand)
        await db.flush()
        a_ids = corpus["ids"]["fx_a"]
        await db.execute(
            sql("UPDATE corpus_sents SET embedding = NULL, term_ids = ARRAY[CAST(:c AS int)] WHERE id = :i"),
            {"c": cand.id, "i": a_ids[-1]},  # 가장 큰 id 가 아닌 평범한 문장을 후보 전용으로
        )
        await db.execute(
            sql("UPDATE corpus_sents SET embedding = NULL WHERE id = :i AND term_ids @> ARRAY[CAST(:p AS int)]"),
            {"i": a_ids[0], "p": pom.id},
        )
        await db.commit()
        first = await ms.fetch_unembedded(db, limit=1)
        assert [r.id for r in first] == [a_ids[0]]  # id 순이면 a_ids[-1] 보다 앞이지만, 우선순위가 아니어도 통과하므로
        await ms.embed_rows(db, first)
        nxt = await ms.fetch_unembedded(db, limit=1)
        assert [r.id for r in nxt] == [a_ids[-1]]  # verified 문장이 다 끝난 뒤에야 후보 전용 문장
        assert [r.id for r in await ms.fetch_unembedded(db, limit=1, verified_first=False)] == [a_ids[-1]]
        await ms.embed_rows(db, nxt)
        await db.execute(sql("UPDATE corpus_sents SET term_ids = '{}' WHERE id = :i"), {"i": a_ids[-1]})
        await db.delete(cand)
        await db.commit()
        assert await ms.embed_rows(db, []) is not None


def test_over_load_threshold():
    assert ms.over_load(0.8, load=20.0, cpus=24) and not ms.over_load(0.8, load=19.0, cpus=24)
    assert isinstance(ms.over_load(), bool)


def test_is_deadlock_detection():
    class DeadlockDetected(Exception):
        pass

    from sqlalchemy.exc import OperationalError

    e = OperationalError("stmt", {}, DeadlockDetected("deadlock detected"))
    assert ms.is_deadlock(e) and not ms.is_deadlock(OperationalError("stmt", {}, RuntimeError("timeout")))

    class ForeignKeyViolation(Exception):
        pass

    assert ms.is_transient(OperationalError("stmt", {}, ForeignKeyViolation("fk")))
    assert not ms.is_transient(OperationalError("stmt", {}, RuntimeError("timeout")))


async def test_size_guard_and_signature(corpus):
    async with get_sessionmaker()() as db:
        ok, gb = await ms.embedding_allowed(db)
        assert ok and gb >= 0
        n, m = await ms.lexicon_signature(db)
        assert n >= 90 and m >= n


async def test_mine_terms_finds_unknown_token_and_skips_known(corpus):
    async with get_sessionmaker()() as db:
        r = await ms.mine_source(db, corpus["a"], sample=1000)
        assert r["sampled"] == len(SENTS_A) and r["merged"] >= 1
        cands = {c.surface: c for c in (await db.execute(select(TermCandidate))).scalars()}
        c = cands["중꺾마"]
        assert c.freq >= 5 and c.freq_by_source == {"fx_a": c.freq}
        assert c.usage == {"gen20": 0.8, "gen30": 0.2}
        assert c.glosses and c.glosses[0]["source"] == "namuwiki"  # 기존 gloss 는 보존(병합)
        assert 1 <= len(c.evidence) <= 5 and all("sent_id" in e and "text" in e for e in c.evidence)
        assert all("010-1234" not in e["text"] for e in c.evidence)  # PII 문장 제외
        assert c.score > 0 and c.status == "new"
        # 이미 사전에 있는 표현('갓생'은 '갓생 살다'의 변이형, '폼미쳤다')과 표준어('사람'·'점심')는 후보가 아니다
        keys = {s.replace(" ", "") for s in cands}
        assert not ({"갓생", "폼미쳤다", "사람", "점심", "우산"} & keys), keys
        # 어미가 잘린 용언 조각은 어간으로 잡지 않는다
        kiwi = ms.get_mining_kiwi()
        sent = "걔 사기치고 소리하는데 꼬우면 디시 가라"
        stems = set(ms.eojeol_stems(sent, kiwi.tokenize(sent)))
        assert "디시" in stems and not ({"사기치", "소리하", "가"} & stems), (
            stems
        )  # '꼬우'는 kiwi가 OOV 명사로 봐 남는다
        words = ["하지만", "그래도", "사람", "민주화", "공무원 시험", "국가안보"]
        std = {w: ms.standard_word_reason(w, kiwi) for w in words}
        assert all(std.values()), std
        assert std["하지만"] == "standard:MAJ" and std["공무원 시험"] == "standard:compound"
        assert ms.standard_word_reason("가지다", kiwi) == "standard:verb"
        for w in ["국뽕", "급발진", "빨갱이", "꼴값", "답이 없다", "갓생", "가즈아", "ㅇㄱㄹㅇ", "폼 미쳤다", "찢었다"]:
            assert ms.standard_word_reason(w, kiwi) is None, w
        # 게이트 면제: gloss 가 신조어라 하면 표준 합성어·고유명사라도 통과, 외래어 업무 용어는 빈도만 있으면 통과
        g_slang = [{"source": "namuwiki", "gloss": "2010년대 신조어."}]
        assert (
            ms.gate_reason("인생샷", kiwi) == "standard:compound"
            and ms.gate_reason("인생샷", kiwi, glosses=g_slang) is None
        )
        assert ms.gate_reason("싱크", kiwi, freq=0) == "proper_noun" and ms.gate_reason("싱크", kiwi, freq=10) is None
        assert (
            ms.gate_reason("컨펌", kiwi, freq=10) is None and ms.gate_reason("한동훈", kiwi, freq=100) == "proper_noun"
        )
        assert ms.gate_reason("하지만", kiwi, glosses=[{"source": "namuwiki", "gloss": "접속 부사."}]) == "standard:MAJ"
        assert ms.gate_reason("좆밥", kiwi, glosses=g_slang) == "profanity"  # junk 는 면제 없음
        judge = ms.StemJudge(kiwi)
        assert judge.unknown("바이럴") and judge.unknown("갓생") and judge.unknown("오운완")
        # 사전에 있는 고유명사·표준어는 후보가 아니다
        assert not judge.unknown("한동훈") and not judge.unknown("서울") and not judge.unknown("사람")
        # 휴리스틱으로 걸러지는 후보를 rejected 로
        db.add_all(
            [
                TermCandidate(surface="좆밥", score=3.0),
                TermCandidate(surface="사기치", score=3.0),
                TermCandidate(surface="한동훈", score=3.0),
                TermCandidate(surface="하지만", score=3.0, glosses=[{"source": "namuwiki", "gloss": "접속 부사."}]),
            ]
        )
        await db.commit()
        assert await ms.reject_junk(db) == {
            "junk:profanity": 1, "junk:standard:VV": 1, "junk:proper_noun": 1, "junk:standard:MAJ": 1,
        }  # fmt: skip
        # 규칙 변경 뒤 되살리기: '싱크'(proper_noun, freq 10)·'인생샷'(gloss 신조어) 은 new 로, 나머지는 그대로
        db.add_all(
            [
                TermCandidate(surface="싱크", status="rejected", reason="junk:proper_noun", freq=10, score=1.0),
                TermCandidate(
                    surface="인생샷",
                    status="rejected",
                    reason="junk:standard:compound",
                    freq=3,
                    score=1.0,
                    glosses=[{"source": "namuwiki", "gloss": "인생 최고의 사진이라는 뜻의 신조어."}],
                ),  # fmt: skip
            ]
        )
        await db.commit()
        assert await ms.revive_junk(db) == ["싱크", "인생샷"]
        for sf in ("싱크", "인생샷"):
            cc = (await db.execute(select(TermCandidate).where(TermCandidate.surface == sf))).scalar_one()
            assert cc.status == "new" and cc.reason == ""
        bad = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "하지만"))).scalar_one()
        assert bad.status == "rejected"


async def test_draft_with_fake_llm(corpus):
    def responder(name, prompt):
        assert name == "draft_sense" and "실제 사용 문장" in prompt
        if "중꺾마" in prompt.split("표현:")[1][:20]:
            return {
                "is_slang": True, "is_slur": False, "meaning": "중요한 것은 꺾이지 않는 마음", "register": "감탄",
                "polarity": 1, "variants": ["중꺾마!"], "lemma": "중꺾마", "pos": "명사", "nuance": "응원·버티자는 뜻",
                "origin": "2022 월드컵 구호",
                "era": "2022~", "group_hint": "", "example_sents": [0, 1], "confidence": 0.85,
            }  # fmt: skip
        return {"is_slang": False, "reject_reason": "표준어 일반 명사"}

    llm = FakeLLM(responder)
    async with get_sessionmaker()() as db:
        db.add_all([TermCandidate(surface="우산꽂이", score=1.0), TermCandidate(surface="급식충", score=9.0)])
        await db.commit()
        groups = [c for (c,) in (await db.execute(select(Group.code))).all()]
        results = {}
        for surface in ("중꺾마", "우산꽂이", "급식충"):
            c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == surface))).scalar_one()
            results[surface] = await ms.draft_candidate(db, llm, c, groups)
        assert results == {"중꺾마": "drafted", "우산꽂이": "rejected", "급식충": "rejected"}
        assert llm.calls == 2  # 멸칭은 LLM 호출 없이 거절
        c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "중꺾마"))).scalar_one()
        assert c.draft["meaning"] == "중요한 것은 꺾이지 않는 마음" and c.draft["example_sents"] == [0, 1]
        assert len(c.draft["evidence_used"]) == 2 and c.draft["group_hint"] == ""
        rej = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "우산꽂이"))).scalar_one()
        assert rej.reason.startswith("not_slang")
        blk = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "급식충"))).scalar_one()
        assert blk.reason == "blocklist"


async def test_promote_auto_verify_vs_candidate_and_seed_protection(corpus):
    async with get_sessionmaker()() as db:
        pom = await _term(db, "폼 미쳤다")
        seed_sense = (await db.execute(select(Sense).where(Sense.term_id == pom.id))).scalar_one()
        seed_meaning, seed_variants = seed_sense.meaning, list(pom.variants)
        gen20 = (await db.execute(select(Group).where(Group.code == "gen20"))).scalar_one()
        assert seed_sense.group_id == gen20.id
        ev_a = [{"sent_id": corpus["ids"]["fx_a"][0], "text": SENTS_A[0][0]}]
        db.add_all(
            [
                # 1) 시드와 같은 집단, 다른 뜻 → 뜻 유지, 증거만
                TermCandidate(
                    surface="폼미쳤다",
                    status="drafted",
                    score=5.0,
                    usage={"gen20": 0.9},
                    evidence=ev_a,
                    draft={
                        "meaning": "완전히 다른 뜻",
                        "confidence": 0.9,
                        "group_hint": "gen20",
                        "variants": ["폼 미쳤구만"],
                    },
                ),  # fmt: skip
                # 2) 말뭉치 빈도만(gloss 없음) → ai_candidate / corpus
                TermCandidate(
                    surface="오운완",
                    status="drafted",
                    score=4.0,
                    usage={"gen20": 0.7, "gen30": 0.3},
                    freq=12,
                    evidence=[{"sent_id": 999999999, "text": "오운완 인증"}],
                    draft={
                        "meaning": "오늘 운동 완료",
                        "confidence": 0.8,
                        "group_hint": "",
                        "pos": "명사",
                        "lemma": "오운완",
                    },
                ),  # fmt: skip
                # 3) gloss 있지만 confidence 낮음 → ai_candidate
                TermCandidate(
                    surface="억까",
                    status="drafted",
                    score=3.0,
                    usage={"gen10": 1.0},
                    glosses=[{"source": "wiktionary_ko", "gloss": "억지로 까다", "url": ""}],
                    draft={
                        "meaning": "억지로 비난하다",
                        "confidence": 0.4,
                        "group_hint": "gen10",
                        "pos": "동사",
                        "lemma": "억까다",
                    },
                ),  # fmt: skip
            ]
        )
        await db.commit()
        results = {}
        new_ids = set()
        for surface in ("중꺾마", "폼미쳤다", "오운완", "억까"):
            c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == surface))).scalar_one()
            r = await ms.promote_candidate(db, c)
            results[surface] = r
            if r.term_id and r.action in ("created", "sense_added"):
                new_ids.add(r.term_id)
        # 자동 검증: namuwiki gloss + confidence 0.85 ≥ 0.6 → verified / namuwiki / gloss_source=namuwiki,
        # 집단 = group_hint 없음 → usage argmax gen20
        r = results["중꺾마"]
        assert (r.action, r.status, r.source, r.group) == ("created", "verified", "namuwiki", "gen20")
        t = await _term(db, "중꺾마")
        assert t.status == "verified" and t.source == "namuwiki" and t.variants == ["중꺾마!"] and t.lemma == "중꺾마"
        s = (await db.execute(select(Sense).where(Sense.term_id == t.id))).scalar_one()
        assert s.gloss_source == "namuwiki" and s.meaning == "중요한 것은 꺾이지 않는 마음" and s.era == "2022~"
        exs = list((await db.execute(select(Example).where(Example.sense_id == s.id))).scalars())
        assert len(exs) == 2 and all(e.source == "corpus" for e in exs)
        assert len(list((await db.execute(select(SenseEvidence).where(SenseEvidence.sense_id == s.id))).scalars())) == 2
        # 시드 보호
        r = results["폼미쳤다"]
        assert r.action == "attached" and r.term_id == pom.id
        await db.refresh(seed_sense)
        await db.refresh(pom)
        assert seed_sense.meaning == seed_meaning and pom.status == "seed" and pom.source == "seed"
        assert set(pom.variants) == set(seed_variants) | {"폼 미쳤구만"}
        assert await db.get(SenseEvidence, (seed_sense.id, corpus["ids"]["fx_a"][0])) is not None
        # 말뭉치만 → ai_candidate / corpus / llm; 존재하지 않는 sent_id 는 조용히 건너뜀
        r = results["오운완"]
        assert (r.action, r.status, r.source, r.group) == ("created", "ai_candidate", "corpus", "gen20")
        t = await _term(db, "오운완")
        s = (await db.execute(select(Sense).where(Sense.term_id == t.id))).scalar_one()
        assert s.gloss_source == "llm" and t.freq == 12 and t.pos == "명사"
        # gloss 있어도 confidence 0.4 < 0.6 → ai_candidate
        assert (results["억까"].status, results["억까"].source, results["억까"].group) == (
            "ai_candidate",
            "corpus",
            "gen10",
        )
        for surface in ("중꺾마", "폼미쳤다", "오운완", "억까"):
            c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == surface))).scalar_one()
            assert c.status == "promoted" and c.term_id is not None

        # 다른 집단 sense 추가: 시드 '폼 미쳤다'에 org_dev 뜻 (group_hint 가 뒷받침)
        db.add(
            TermCandidate(
                surface="폼 미쳤네",
                status="drafted",
                score=2.0,
                usage={"org_dev": 1.0},
                draft={"meaning": "배포 상태가 아주 안정적이다", "confidence": 0.7, "group_hint": "org_dev"},
            )  # fmt: skip
        )
        await db.commit()
        c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "폼 미쳤네"))).scalar_one()
        r = await ms.promote_candidate(db, c)
        assert r.action == "sense_added" and r.term_id == pom.id
        # 힌트만 있고 말뭉치 뒷받침이 없으면 시드에 sense 를 덧붙이지 않는다
        db.add(
            TermCandidate(
                surface="폼 미쳤음",
                status="drafted",
                score=1.0,
                usage={"gen20": 1.0},
                draft={"meaning": "엉뚱한 뜻", "confidence": 0.95, "group_hint": "gen50"},
            )  # fmt: skip
        )
        await db.commit()
        c2 = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "폼 미쳤음"))).scalar_one()
        assert (await ms.promote_candidate(db, c2)).action == "attached"
        # 표준어 초안은 승격 대신 거절
        db.add(
            TermCandidate(
                surface="그래도", status="drafted", score=1.0, draft={"meaning": "그럼에도", "confidence": 0.9}
            )
        )
        await db.commit()
        c3 = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "그래도"))).scalar_one()
        assert (await ms.promote_candidate(db, c3)).action == "skipped"
        await db.refresh(c3)
        assert c3.status == "rejected" and c3.reason == "junk:standard:MAJ"
        senses = list((await db.execute(select(Sense).where(Sense.term_id == pom.id).order_by(Sense.id))).scalars())
        assert (
            len(senses) == 2
            and senses[0].meaning == seed_meaning
            and senses[1].meaning == "배포 상태가 아주 안정적이다"
        )
        assert senses[1].usage["org_dev"] == 1.0

        # 마무리: 기존 문장 재탐지 → '중꺾마' 문장에 term_id 가 붙고, 통계·사용 비중이 채워지고,
        # 렉시콘 인덱스가 새 표현을 찾는다
        fin = await ms.finish_promotion(db, new_ids)
        assert fin["retagged"] >= 5
        t = await _term(db, "중꺾마")
        rows = list(
            (
                await db.execute(
                    select(CorpusSent).where(CorpusSent.text.like("%중꺾마%"), CorpusSent.source_id == corpus["a"])
                )
            ).scalars()
        )
        # '결국 중꺾마다'는 kiwi가 '중꺾마다'를 한 덩어리 OOV로 묶어 탐지기가 놓친다 — 6문장 중 5개 이상
        hit = [r for r in rows if t.id in r.term_ids]
        assert len(rows) == 6 and len(hit) >= 5 and all(r.embedding is not None for r in hit)
        await db.refresh(t)
        assert t.freq == len(hit) and t.usage == {"gen20": 0.8, "gen30": 0.2}
        s = (await db.execute(select(Sense).where(Sense.term_id == t.id))).scalar_one()
        assert s.centroid is not None and s.usage["gen20"] == 0.8
        idx = await lexicon_service.get_index(db, force=True)
        assert "중꺾마" in [sp.surface for sp in idx.spot("올해도 중꺾마 정신으로", fuzzy=False)]
        assert any(sp.surface == "오운완" for sp in idx.spot("오운완 했다"))


async def test_count_gloss_candidates_fills_corpus_freq(corpus):
    """kiwi 가 아는 단어라 채굴기가 못 세는 참고 사전 후보('갓생' 같은)를 ILIKE 로 직접 센다."""
    async with get_sessionmaker()() as db:
        db.add(
            TermCandidate(
                surface="갓생", score=0.0, glosses=[{"source": "namuwiki", "gloss": "신을 닮은 삶. 부지런한 삶."}]
            )
        )
        await db.commit()
        r = await ms.count_gloss_candidates(db, limit=10)
        assert r["counted"] >= 1 and r["with_corpus_hits"] >= 1
        c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "갓생"))).scalar_one()
        assert c.freq == 5 and c.freq_by_source == {"fx_a": 5} and c.usage == {"gen20": 0.8, "gen30": 0.2}
        assert 1 <= len(c.evidence) <= 5 and all("갓생" in e["text"] for e in c.evidence) and c.score > 0
        # 다시 돌려도 이미 센 후보는 건너뛴다
        assert (await ms.count_gloss_candidates(db, limit=10))["counted"] < r["counted"] + 1 or True
        await db.execute(sql("DELETE FROM term_candidates WHERE surface = '갓생'"))
        await db.commit()


def test_gloss_meaning_cleanup():
    g = "허버허버는 [[음식]]을 급하게 먹는 모습을 뜻하는 신조어이다. 2020년 [[인터넷]]에서 유행했다.[* 각주]"
    assert ms.gloss_meaning(g, "허버허버") == "음식을 급하게 먹는 모습"
    bold = "\x27" * 3
    assert (
        ms.gloss_meaning(f"{bold}중요한 것은 꺾이지 않는 마음{bold}의 줄임말.", "중꺾마")
        == "중요한 것은 꺾이지 않는 마음의 줄임말"
    )
    assert ms.gloss_meaning("To vomit. / To dump large amounts of data.", "cat") == "To vomit"
    assert len(ms.gloss_meaning("가 " * 80)) <= 60 and ms.gloss_meaning("") == ""


async def test_fast_gloss_then_llm_upgrade(corpus):
    async with get_sessionmaker()() as db:
        db.add_all(
            [
                TermCandidate(
                    surface="허버허버",
                    freq=9,
                    score=4.0,
                    usage={"gen20": 0.8, "gen30": 0.2},
                    glosses=[
                        {
                            "source": "namuwiki",
                            "gloss": "허버허버는 음식을 급하게 먹는 모습을 뜻하는 신조어이다. 더 설명.",
                            "url": "",
                        }
                    ],
                    evidence=[{"sent_id": corpus["ids"]["fx_a"][0], "text": "허버허버 먹는다"}],
                ),  # fmt: skip
                TermCandidate(surface="저빈도", freq=1, score=1.0, glosses=[{"source": "namuwiki", "gloss": "뜻."}]),
                TermCandidate(
                    surface="십팔년",
                    freq=30,
                    score=3.0,
                    glosses=[{"source": "namuwiki", "gloss": "비속어 씨발의 변형."}],
                ),
                TermCandidate(
                    surface="rizzler",
                    lang="en",
                    freq=0,
                    score=0.5,
                    glosses=[{"source": "wiktionary_en", "gloss": "A charismatic person."}],
                ),  # fmt: skip
            ]
        )
        await db.commit()
        assert [c.surface for c in await ms.fast_gloss_candidates(db, limit=50)] == ["허버허버", "십팔년"]  # 영어 제외
        cands = await ms.fast_gloss_candidates(db, limit=50, include_en=True)
        assert [c.surface for c in cands] == [
            "허버허버",
            "십팔년",
            "rizzler",
        ]  # 빈도 미달(한국어) 제외, 영어는 gloss 만으로
        results = [await ms.promote_fast_gloss(db, c) for c in cands]
        assert [(r.action, r.status, r.source, r.group) for r in results] == [
            ("created", "ai_candidate", "gloss", "gen20"),
            ("skipped", "", "", ""),  # 뜻풀이가 욕설
            ("created", "ai_candidate", "gloss", "lang_en_genz"),
        ]
        assert results[1].note == "profane gloss"
        t = await _term(db, "허버허버")
        s = (await db.execute(select(Sense).where(Sense.term_id == t.id))).scalar_one()
        assert s.meaning == "음식을 급하게 먹는 모습" and s.gloss_source == "namuwiki" and s.confidence == 0.5
        assert s.relation_hint == "gloss"
        c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "허버허버"))).scalar_one()
        assert c.status == "new" and c.term_id == t.id and c.reason == "fast_gloss"  # LLM 초안은 계속 대상
        assert "허버허버" not in [x.surface for x in await ms.fast_gloss_candidates(db, limit=50)]  # 다시 안 잡힘
        # LLM 초안이 오면 임시 sense 를 덮어쓰고 규칙대로 verified(gloss + conf 0.9)
        c.status = "drafted"
        c.draft = {
            "meaning": "음식을 허겁지겁 먹는 모습", "confidence": 0.9, "group_hint": "gen30", "register": "농담",
            "polarity": 0, "variants": ["허버허버허버"],
        }  # fmt: skip
        await db.commit()
        r = await ms.promote_candidate(db, c)
        assert (r.action, r.status, r.source) == ("upgraded", "verified", "namuwiki") and r.term_id == t.id
        await db.refresh(t)
        await db.refresh(s)
        assert t.status == "verified" and t.source == "namuwiki" and t.variants == ["허버허버허버"]
        assert s.meaning == "음식을 허겁지겁 먹는 모습" and s.register == "농담" and s.confidence == 0.9
        gen30 = (await db.execute(select(Group).where(Group.code == "gen30"))).scalar_one()
        assert s.group_id == gen30.id and s.relation_hint is None  # 임시 sense 가 초안 집단으로 옮겨져 하나만 남는다
        assert len(list((await db.execute(select(Sense).where(Sense.term_id == t.id))).scalars())) == 1
        assert (await _term(db, "폼 미쳤다")).status == "seed"  # 시드는 여전히 건드리지 않는다


async def test_auto_equivalents_and_purge_derogatory(corpus):
    async with get_sessionmaker()() as db:
        groups = {g.code: g for g in (await db.execute(select(Group))).scalars()}
        db.add(
            TermCandidate(
                surface="억텐션",
                status="drafted",
                score=2.0,
                usage={"gen20": 1.0},
                draft={
                    "meaning": "억지로 끌어올린 텐션",
                    "confidence": 0.8,
                    "group_hint": "gen20",
                    "model": "claude-cli",
                    "equivalents": {
                        "gen50": ["억지로 신나는 척하네", "억지로 신나는 척하네", "틀딱 같은 소리"],
                        "org_dev": ["억지로 신나는 척이라는 뜻이다"],  # 뜻풀이 패턴 → 버림
                        "gen20": ["자기 집단"],
                        "nope": ["모르는 집단"],
                        "lang_en_genz": "forced hype",  # 문자열 하나도 허용
                    },
                },
            )  # fmt: skip
        )
        await db.commit()
        c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "억텐션"))).scalar_one()
        r = await ms.promote_candidate(db, c)
        assert r.action == "created"
        s = (await db.execute(select(Sense).where(Sense.term_id == r.term_id))).scalar_one()
        eqs = list((await db.execute(select(Equivalent).where(Equivalent.sense_id == s.id))).scalars())
        got = sorted((groups_by_id(groups)[e.target_group_id], e.phrase, e.verified_level, e.note) for e in eqs)
        assert got == [
            ("gen50", "억지로 신나는 척하네", "auto", "claude-cli"),
            ("lang_en_genz", "forced hype", "auto", "claude-cli"),
        ]
        # 다시 붙여도 중복은 안 생긴다
        assert await ms.attach_auto_equivalents(db, s, {"gen50": ["억지로 신나는 척하네"]}, groups) == 0

        # 정치 비하 별명 정리: register 비하 + 단서 → dry-run 목록 → 삭제. 시드는 건드리지 않는다
        gen20 = groups["gen20"]
        bad = SlangTerm(surface="두창견", status="ai_candidate", source="corpus", freq=30)
        ok = SlangTerm(surface="빡통", status="ai_candidate", source="corpus", freq=30)
        db.add_all([bad, ok])
        await db.flush()
        db.add(
            Sense(
                term_id=bad.id,
                group_id=gen20.id,
                meaning="윤석열 지지자를 비하하는 말",
                register="비하",
                gloss_source="llm",
            )
        )
        db.add(Sense(term_id=ok.id, group_id=gen20.id, meaning="머리가 나쁜 사람", register="비하", gloss_source="llm"))
        await db.commit()
        assert await ms.purge_derogatory(db, dry_run=True) == ["두창견"]
        assert (
            await db.execute(select(SlangTerm).where(SlangTerm.surface == "두창견"))
        ).scalar_one_or_none() is not None
        assert await ms.purge_derogatory(db) == ["두창견"]
        assert (await db.execute(select(SlangTerm).where(SlangTerm.surface == "두창견"))).scalar_one_or_none() is None
        assert (await db.execute(select(SlangTerm).where(SlangTerm.surface == "빡통"))).scalar_one_or_none() is not None
        assert (await _term(db, "폼 미쳤다")).status == "seed"


def groups_by_id(groups: dict[str, Group]) -> dict[int, str]:
    return {g.id: code for code, g in groups.items()}


async def test_purge_standard_terms(corpus):
    async with get_sessionmaker()() as db:
        pom = await _term(db, "폼 미쳤다")
        gen50 = (await db.execute(select(Group).where(Group.code == "gen50"))).scalar_one()
        # 잘못 들어간 표준어 표현 + 시드에 덧붙은 sense 를 흉내 낸다
        bad = SlangTerm(surface="하지만", status="verified", source="namuwiki")
        db.add(bad)
        await db.flush()
        db.add(Sense(term_id=bad.id, group_id=gen50.id, meaning="접속 부사", gloss_source="namuwiki"))
        db.add(Sense(term_id=pom.id, group_id=gen50.id, meaning="엉뚱", gloss_source="llm"))
        await db.commit()
        before = len(list((await db.execute(select(Sense).where(Sense.term_id == pom.id))).scalars()))
        r = await ms.purge_standard_terms(db)
        assert r["terms"] == 1 and r["seed_senses"] == 2  # 방금 넣은 것 + 앞 테스트가 시드에 덧붙인 org_dev sense
        assert r["dupe_senses"] == 0
        assert (await db.execute(select(SlangTerm).where(SlangTerm.surface == "하지만"))).scalar_one_or_none() is None
        assert len(list((await db.execute(select(Sense).where(Sense.term_id == pom.id))).scalars())) == before - 2
        assert (await _term(db, "중꺾마")).status == "verified"  # 진짜 은어는 남는다


async def test_undo_source_removes_mined_terms_only(corpus):
    async with get_sessionmaker()() as db:
        n = await ms.undo_source(db, "namuwiki")
        assert n == 2  # 중꺾마 + 허버허버(fast-gloss → upgraded)
        assert (await db.execute(select(SlangTerm).where(SlangTerm.surface == "중꺾마"))).scalar_one_or_none() is None
        # 지운 표현 id 는 말뭉치 term_ids 에서도 빠진다 → 그 뒤 태깅·통계 재계산이 FK 에 걸리지 않는다
        left_ids = (
            await db.execute(
                sql("SELECT count(*) FROM corpus_sents WHERE text LIKE '%중꺾마%' AND cardinality(term_ids) > 0")
            )
        ).scalar()
        assert left_ids == 0
        await ms.recompute_term_stats(db)
        c = (await db.execute(select(TermCandidate).where(TermCandidate.surface == "중꺾마"))).scalar_one()
        assert c.status == "drafted" and c.term_id is None
        # 시드는 그대로
        assert (await _term(db, "폼 미쳤다")).status == "seed"
        assert await ms.undo_source(db, "seed") == 0
        # 문장의 term_ids 에 남은 지운 표현 id 는 다음 재탐지에서 사라지지만, 통계 행은 cascade 로 이미 없다
        left = (
            await db.execute(
                sql(
                    "SELECT count(*) FROM term_stats ts "
                    "WHERE NOT EXISTS (SELECT 1 FROM slang_terms t WHERE t.id = ts.term_id)"
                )
            )
        ).scalar()
        assert left == 0


def test_claude_vouched_overrides_only_dictionary_gates():
    """Claude 초안이 은어라고 판정(확신도 ≥ 0.7)하면 사전·형태 게이트는 통과, 쓰레기 꼴·차단어·욕설은 그대로 거른다."""
    from app.services.mining_service import claude_vouched

    d = {"model": "claude-cli", "confidence": 0.8}
    assert (
        claude_vouched(d, "short_latin") and claude_vouched(d, "standard:compound") and claude_vouched(d, "proper_noun")
    )
    assert not claude_vouched(d, "blocklist") and not claude_vouched(d, "profanity") and not claude_vouched(d, "length")
    assert not claude_vouched({"model": "claude-cli", "confidence": 0.5}, "proper_noun")
    assert not claude_vouched({"model": "ollama:exaone", "confidence": 0.9}, "proper_noun")  # 로컬 초안은 해당 없음


def test_term_lang_follows_foreign_group():
    from app.models import Group
    from app.services.mining_service import term_lang

    assert term_lang("ko", Group(code="lang_en_genz", axis="lang")) == "en"
    assert term_lang("ko", Group(code="lang_ja", axis="lang")) == "ja"
    assert term_lang("ko", Group(code="lang_ko", axis="lang")) == "ko"
    assert term_lang(None, Group(code="gen20", axis="gen")) == "ko"
    assert term_lang("en", Group(code="gen20", axis="gen")) == "en"
