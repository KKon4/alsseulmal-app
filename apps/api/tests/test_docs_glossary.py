"""서류 용어 사전 ('용어' 탭, ADR-016): 사전의 꼴 · 찾는 규칙(겹침·문서 종류) · 엔진 결과 · 찾기."""

import re
from datetime import date

import pytest

from app.docs import engine, glossary, samples, types
from app.docs import text as T

TODAY = date(2026, 11, 26)


def _hits(text: str, doc_type: str = "") -> dict[str, glossary.Hit]:
    norm = T.normalize(text)
    return {h.term.term: h for h in glossary.find(norm, T.segments(norm), doc_type)}


def _sample(code: str) -> str:
    return samples.render(samples.BY_CODE[code].template, TODAY)


# ---------------------------------------------------------------- 사전의 꼴
def test_terms_are_well_formed() -> None:
    codes = [t.code for t in glossary.TERMS]
    names = [t.term for t in glossary.TERMS]
    assert len(codes) == len(set(codes))
    assert len(names) == len(set(names))
    assert len(glossary.TERMS) >= 120
    for t in glossary.TERMS:
        assert t.domain in glossary.DOMAIN_LABEL, t.code
        assert t.code.split(".")[0] == t.domain, t.code
        assert "요" in t.easy and t.easy.endswith("."), t.code  # 해요체 한 문장 이상
        assert t.en[0] and t.en[1], t.code
        assert all(d in types.BY_CODE for d in t.docs), t.code
        assert not re.compile(t.pattern).match(""), t.code  # 빈 문자열에 걸리지 않는다


def test_every_domain_has_terms() -> None:
    for code, _label, _en in glossary.DOMAINS:
        assert any(t.domain == code for t in glossary.TERMS), code


@pytest.mark.parametrize("bad", ["(?<", "(?P", "\\b", "\\B", "\\w", "\\W", "\\s", "\\S", "\\d", "\\D", "\\Z", "\\A"])
def test_patterns_use_only_syntax_shared_with_browsers(bad: str) -> None:
    """프로토타입(HTML 한 장)이 같은 패턴을 브라우저 정규식으로 돌린다 — 두 엔진이 다르게 읽는 문법은 쓰지 않는다."""
    for t in glossary.TERMS:
        assert bad not in t.pattern, t.code


# 앞뒤 글자를 보고서야 걸리는 용어는 실제로 쓰이는 꼴로 확인한다
_IN_CONTEXT = {"common.parties": ('(이하 "갑")',)}


def test_term_matches_its_own_headword_or_alias() -> None:
    """표제어(또는 표제어를 이루는 낱말)를 그대로 쓴 문장에서는 그 용어가 걸려야 한다."""
    for t in glossary.TERMS:
        words = [w for w in re.split(r"[·() ]+", t.term) if w and not w.endswith("%")]
        docs = t.docs[0] if t.docs else ""
        found = False
        for w in [t.term, *words, *t.aliases, *_IN_CONTEXT.get(t.code, ())]:
            text = f"1. 본 계약에서 5인 {w}를 정한다."
            if t.term in _hits(text, docs):
                found = True
                break
        assert found, t.code


# ---------------------------------------------------------------- 찾는 규칙
def test_longer_term_wins_over_the_word_inside_it() -> None:
    h = _hits("을구에 근저당권설정 1건, 갑구에 가압류 1건이 있고 납부지연가산세가 붙는다.")
    assert h["근저당권"].count == 1
    assert h["가압류"].count == 1
    assert "압류" not in h  # '가압류' 안의 '압류'는 세지 않는다
    assert h["납부지연가산세"].count == 1
    assert "가산세" not in h
    assert "을구" in h and "갑구" in h


def test_both_counted_when_they_appear_separately() -> None:
    h = _hits("가압류가 있다. 세금 체납으로 압류도 있다. 가산세와 납부지연가산세를 구분한다.")
    assert h["가압류"].count == 1 and h["압류"].count == 1
    assert h["가산세"].count == 1 and h["납부지연가산세"].count == 1


@pytest.mark.parametrize(
    "text",
    [
        "새로운 임차인을 구할 때까지 차임을 부담한다.",  # '을 구' 는 등기부의 을구가 아니다
        "보증금은 새로운 임차인을구한 후에 반환한다.",
        "이전 대표가 서명하였다.",  # '전 대' 는 전대가 아니다
    ],
)
def test_no_false_positive_on_look_alikes(text: str) -> None:
    h = _hits(text, "lease")
    assert "을구" not in h
    assert "전대" not in h


def test_same_word_differs_by_document_type() -> None:
    lease = _hits("계약기간 중 중도 해지하는 경우", "lease")
    labor = _hits("계약기간: 1년", "labor_contract")
    other = _hits("계약기간: 1년", "unknown")
    assert "임대차기간" in lease and "기간제 (계약기간)" not in lease
    assert "기간제 (계약기간)" in labor and "임대차기간" not in labor
    assert "임대차기간" not in other and "기간제 (계약기간)" not in other  # 종류를 모르면 한쪽 뜻으로 단정하지 않는다
    assert "정산" in _hits("사업 종료 후 30일 이내에 정산한다.", "grant_notice")
    assert "정산" not in _hits("관리비는 퇴실 시 정산한다.", "lease")


def test_spaced_headings_are_found() -> None:
    h = _hits(_sample("registry"), "registry")
    assert {"표제부", "갑구", "을구", "근저당권", "채권최고액", "가압류", "열람일시"} <= set(h)
    assert h["근저당권"].count == 4  # 근저당권설정 2 + 근저당권자 2
    assert h["표제부"].seg is not None and "표 제 부" in h["표제부"].seg.text


@pytest.mark.parametrize(
    ("code", "expect"),
    [
        ("lease", {"임대인", "임차인", "보증금", "차임", "특약", "전입신고", "근저당권", "예금주", "중개보수"}),
        ("special", {"계약갱신요구권", "원상복구 (원상회복)", "면책", "공제"}),
        ("vat", {"납부고지서", "부가가치세", "납부기한", "납부지연가산세", "이의신청", "심사청구·심판청구"}),
        ("letter", {"과세자료", "해명 (소명) 요청", "종합소득세", "제출기한·제출서류", "세금계산서"}),
        ("labor", {"근로계약", "수습", "소정근로시간", "연장·야간·휴일근로수당", "포괄임금", "임금지급일"}),
        ("grant", {"소상공인", "상시근로자", "미만·이하·초과·이상", "신청기간", "제외대상", "환수", "체납"}),
    ],
)
def test_sample_documents_yield_their_key_terms(code: str, expect: set[str]) -> None:
    smp = samples.BY_CODE[code]
    assert expect <= set(_hits(_sample(code), smp.doc_type))


# ---------------------------------------------------------------- 엔진 결과
def test_engine_reports_terms_with_source() -> None:
    a = engine.analyze(_sample("lease"), today=TODAY)
    by = {t.term: t for t in a.terms}
    assert len(a.terms) >= 15
    assert [t.start for t in a.terms] == sorted(t.start for t in a.terms)  # 서류에 나온 순서
    t = by["전입신고"]
    assert t.clause == "특약 ③" and "전입신고" in t.quote
    assert a.text[t.start : t.end] == "전입신고"
    assert t.spans == [(t.start, t.end)]
    lessor = by["임대인"]
    assert len(lessor.spans) == lessor.count and all(a.text[s:e] == "임대인" for s, e in lessor.spans)
    assert [t.quote[s:e] for s, e, _ in t.hl] == ["전입신고"]
    assert all(kind == "term" for _, _, kind in t.hl)
    assert "14일" in t.explain and t.basis.startswith("주민등록법")
    # 원문에 없는 말은 싣지 않는다
    assert "확정일자" not in by and "가압류" not in by
    for term in a.terms:
        assert term.count >= 1 and term.quote
        for s, e, _ in term.hl:
            assert 0 <= s < e <= len(term.quote)


def test_engine_marks_every_occurrence_in_the_quoted_sentence() -> None:
    a = engine.analyze(
        "임대인 김가상과 임차인 이예시는 임대인의 주택에 대하여 임대차 계약을 체결한다. " * 3, today=TODAY
    )
    t = next(x for x in a.terms if x.term == "임대인")
    assert t.count == 6
    assert [t.quote[s:e] for s, e, _ in t.hl] == ["임대인", "임대인"]  # 발췌한 문장 안의 두 곳


def test_engine_terms_follow_level_and_language() -> None:
    easy = {t.code: t for t in engine.analyze(_sample("registry"), today=TODAY, level="easy").terms}
    detail = {t.code: t for t in engine.analyze(_sample("registry"), today=TODAY, level="detail").terms}
    en = {t.code: t for t in engine.analyze(_sample("registry"), today=TODAY, lang="en").terms}
    code = "registry.mortgage"
    assert detail[code].explain.startswith(easy[code].explain) and len(detail[code].explain) > len(easy[code].explain)
    assert en[code].name.startswith("Mortgage") and en[code].term == "근저당권"
    assert re.search(r"[A-Za-z]", en[code].explain) and not re.search(r"[가-힣]", en[code].explain)
    assert en[code].clause == easy[code].clause


def test_engine_terms_empty_when_nothing_matches() -> None:
    assert engine.analyze("오늘 날씨가 맑습니다. 내일 다시 연락드리겠습니다.", today=TODAY).terms == []


# ---------------------------------------------------------------- 찾기
def test_search_ranks_headword_then_alias_then_text() -> None:
    assert glossary.search("근저당")[0].term == "근저당권"
    assert glossary.search("복비")[0].term == "중개보수"
    assert glossary.search(" 확정 일자 ")[0].term == "확정일자"  # 띄어쓰기는 무시
    assert glossary.search("VAT")[0].term == "부가가치세"
    assert glossary.search("mortgage")[0].term == "근저당권"
    assert any(t.term == "전입신고" for t in glossary.search("주민센터"))  # 뜻풀이 안의 낱말


def test_search_does_not_invent_meanings() -> None:
    assert glossary.search("스파이크") == []
    assert glossary.search("  ") == []
