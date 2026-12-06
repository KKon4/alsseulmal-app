"""문서 분석 엔진 (ADR-015): 정규화·날짜/금액 읽기·개인정보 가리기·유형 판별·위험 규칙·기한 출처·원문 대조·시즌 달력.

DB·LLM 없이 도는 순수 함수 테스트. 가상 예시 문서 7종이 회귀 기준이다.
"""

from datetime import date, timedelta

import pytest

from app.docs import contrast, deadlines, engine, samples, season, types
from app.docs import text as T

TODAY = date(2026, 11, 25)  # 수요일


def run(code: str, **kw):
    return engine.analyze(samples.render(samples.BY_CODE[code].template, TODAY), today=TODAY, **kw)


# ---------------------------------------------------------------- text
@pytest.mark.parametrize(
    ("raw", "joined"),
    [
        # PDF·사진에서 읽은 글: 날짜·금액 바로 앞에서 줄이 끊긴다
        ("임대차기간은 인도일로부터 아래의 날짜인\n2028. 11. 23.까지로 한다.", True),
        ("차임 월 금 300,000원으로 한다. 계약금 금\n12,000,000원은 계약 시 지급한다.", True),
        ("이 고지에 이의가 있으면 고지서를 받은 날부터\n90일 이내에 이의신청을 할 수 있습니다.", True),
        ("납부기한은 아래와 같으며 기한을 넘기지 않도록\n12월 10일까지 납부하시기 바랍니다.", True),
        # 날짜 한가운데서 끊긴 줄
        ("임대차기간은 인도일로부터 2028.\n11. 23.까지로 한다.", True),
        ("임대차기간은 인도일로부터 2028. 11.\n23.까지로 한다.", True),
        ("신청서는 2026.\n12. 3.(목)까지 제출하여야 한다.", True),
        # 연도로 끝난 줄 뒤의 목록 번호는 날짜가 아니다
        ("기준 연도는 2026.\n1. 신청 방법은 다음과 같다", False),
        ("접수 기간은 2026. 11.\n3. 지원 내용", False),
        # 새 항목은 이어 붙이지 않는다: 목록 번호 · 등기부의 순위번호 줄
        ("다음 각 호의 서류를 기한 안에 제출하여야 한다\n1. 신청서 2. 사업자등록증 사본", False),
        ("다음 각 호의 서류를 기한 안에 제출하여야 한다\n12) 그 밖에 필요한 서류", False),
        ("1 소유권보존 2015년3월10일 제1234호 소유자 최처음\n2 소유권이전 2021년6월15일 제5678호 소유자 김가상", False),
        ("1 소유권보존 2015년3월10일 제1234호 소유자 최처음\n3 가압류 2026년9월2일 제9012호", False),
    ],
)
def test_normalize_joins_lines_broken_before_a_date_or_amount(raw, joined):
    n = T.normalize(raw)
    assert len(n) == len(raw)
    assert ("\n" not in n) is joined


def test_parenthesized_item_numbers_from_recognized_text():
    """사진에서 읽은 글은 특약의 ②③ 을 '(2)' '(3)' 으로 읽는다 — 그래도 몇 번 특약인지 알아야 근거에 적을 수 있다."""
    text = T.normalize(
        "[특약사항]\n(2) 시설물의 수리 및 수선은 사유를 불문하고 모두 임차인이 부담한다.\n"
        "'3) 임차인은 2026. 11. 28.까지 전입신고를 마친다.\n4. 관리비는 별도로 한다."
    )
    assert [s.clause for s in T.segments(text)] == ["특약", "특약 2", "특약 3", "특약 4"]
    a = engine.analyze("주택임대차계약서\n임대인 김가상 임차인 이예시 보증금 금 10,000,000원\n" + text, today=TODAY)
    assert {f.code: f.clause for f in a.findings}["lease.repair_all_tenant"] == "특약 2"


def test_wrapped_lease_term_is_still_read():
    """줄이 끊긴 PDF 글에서도 만료일을 읽는다 — 이어 붙이지 않으면 인도일을 만료일로 잘못 읽었다."""
    raw = samples.render(samples.BY_CODE["lease"].template, TODAY).replace(
        "임대차기간은 인도일로부터 ", "임대차기간은 인도일로부터\n"
    )
    assert "인도일로부터\n" in raw
    a = engine.analyze(raw, today=TODAY)
    whole = engine.analyze(samples.render(samples.BY_CODE["lease"].template, TODAY), today=TODAY)
    assert {f.key: f.value for f in a.facts} == {f.key: f.value for f in whole.facts}
    assert [(d.code, d.due, d.provenance) for d in a.deadlines] == [
        (d.code, d.due, d.provenance) for d in whole.deadlines
    ]


def test_normalize_joins_wrapped_lines_without_changing_length():
    raw = "② 임대인은 잔금 지급일 다음 날까지 임차주택에 근저당권 등 새로운\n권리를 설정하지 않는다.\n납부기한 2026. 12. 5.\n보증금 금 1,000원"
    n = T.normalize(raw)
    assert len(n) == len(raw)  # 줄 이어 붙이기는 글자 수를 바꾸지 않는다 → 발췌 위치가 원문 위치
    assert "새로운 권리를 설정하지 않는다." in n  # 문단 중간에서 끊긴 줄은 잇고
    assert "않는다.\n납부기한 2026. 12. 5.\n보증금" in n  # 새 항목·'이름 값' 줄은 잇지 않는다
    assert T.normalize("１２３，４５６원　～") == "123,456원 ~"  # 전각 → 반각


def test_segments_carry_clause_labels():
    text = T.normalize(
        "제2조(임대차기간) 임대차기간은 2028. 1. 1.까지로 한다.\n[특약사항]\n① 가.\n③ 임차인은 전입신고를 마친다. 다만 예외로 한다.\n\n"
        "2026. 1. 1.\n【 을 구 】\n순위번호 2 근저당권설정 채권최고액 금1,000원\n열람일시 : 2026년1월1일"
    )
    segs = T.segments(text)

    def clause(prefix: str) -> str:
        return next(s.clause for s in segs if s.text.startswith(prefix))

    assert clause("제2조(임대차기간)") == "제2조"
    assert clause("③ 임차인은") == "특약 ③" and clause("다만 예외로") == "특약 ③"  # 같은 항목의 다음 문장
    assert clause("2026. 1. 1.") == ""  # 빈 줄 뒤 서명란은 특약에 속하지 않는다
    assert clause("순위번호 2") == "을구 2번"
    assert clause("열람일시") == ""


@pytest.mark.parametrize(
    "text,expected",
    [
        ("2026. 11. 18.까지", [date(2026, 11, 18)]),
        ("2026.11.18 / 2026-11-19 / 2026/11/20", [date(2026, 11, 18), date(2026, 11, 19), date(2026, 11, 20)]),
        ("2026년 11월 18일(수)", [date(2026, 11, 18)]),
        ("2026년11월18일", [date(2026, 11, 18)]),
        ("'26. 11. 18.", [date(2026, 11, 18)]),
        ("신청기간: 2026. 11. 28. ~ 12. 13. 18:00까지", [date(2026, 11, 28), date(2026, 12, 13)]),
        ("신청기간: 2026. 12. 20. ~ 1. 10.", [date(2026, 12, 20), date(2027, 1, 10)]),  # 해를 넘기는 범위
        ("납부기한 11/25(수)", [date(2026, 11, 25)]),
        ("12월 5일까지 납부", [date(2026, 12, 5)]),
        ("지분 1/2 을 가진다", []),  # 기한 낱말이 없으면 분수
        ("2026. 13. 40.", []),  # 없는 날짜
        ("제5679호 3.3㎡", []),
    ],
)
def test_find_dates(text, expected):
    assert [h.day for h in T.find_dates(text, TODAY)] == expected


def test_find_dates_marks_inferred_year():
    hits = T.find_dates("2026. 11. 28. ~ 12. 13.", TODAY)
    assert [h.full for h in hits] == [True, False]
    assert not T.find_dates("11월 30일까지", TODAY)[0].full


@pytest.mark.parametrize(
    "text,value",
    [
        ("금 120,000,000원", 120_000_000),
        ("1억 2,000만원", 120_000_000),
        ("금 일억이천만원정", 120_000_000),
        ("5천만원", 50_000_000),
        ("300만원", 3_000_000),
        ("3억원", 300_000_000),
        ("₩ 45,000원", 45_000),
        ("월 금 300,000원", 300_000),
        ("보증금 2천\n만원", 20_000_000),  # 금액 한가운데에서 줄이 끊긴 글 (예전에는 예외가 났다)
        ("1억\n5천만원", 150_000_000),
    ],
)
def test_find_amounts(text, value):
    assert [a.value for a in T.find_amounts(text)] == [value]


def test_fmt_krw_and_dates():
    assert (
        T.fmt_krw(132_000_000) == "1억 3,200만원"
        and T.fmt_krw(300_000) == "30만원"
        and T.fmt_krw(1_250_500) == "1,250,500원"
    )
    assert T.fmt_date(date(2026, 11, 28)) == "11/28(토)"
    assert T.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28) and T.add_months(date(2028, 11, 23), -2) == date(
        2028, 9, 23
    )
    assert T.next_weekday(date(2026, 11, 28)) == date(2026, 11, 30)  # 토 → 월


def test_mask_pii_keeps_length_and_dates():
    src = "주민 900101-1234567 연락처 010-1234-5678 가상은행 110-234-567890 사업자 123-45-67890 납부번호 0126123456789012 날짜 2026-11-18 금 1,000,000원"
    out = T.mask_pii(src)
    assert len(out) == len(src)
    for secret in ("1234567", "1234-5678", "234-567890", "67890 납", "0126123456789012"):
        assert secret not in out
    assert "900101-1******" in out and "2026-11-18" in out and "1,000,000원" in out  # 날짜·금액은 그대로


# ---------------------------------------------------------------- 원문 대조
def test_highlights_mark_decisive_details():
    q = "제출서류: 매출 관련 장부, 세금계산서 및 통장 사본을 2026. 12. 2.까지 제출하지 아니하면 금 8,400,000원이 부과된다"
    kinds = {(q[s:e], k) for s, e, k in contrast.highlights(q, TODAY)}
    assert {
        ("2026. 12. 2.", "date"),
        ("금 8,400,000원", "amount"),
        ("및", "conj"),
        (",", "comma"),
        ("까지", "qty"),
        ("아니하면", "neg"),
    } <= kinds
    q2 = "상시근로자 수가 5인 미만이고 매출액이 3억원 이하인 업체"
    assert {(q2[s:e], k) for s, e, k in contrast.highlights(q2, TODAY)} >= {
        ("미만", "qty"),
        ("이하", "qty"),
        ("3억원", "amount"),
    }
    assert "comma" not in {
        k for _, _, k in contrast.highlights("도배, 장판 비용", TODAY)
    }  # 접속어가 없는 쉼표는 강조하지 않는다
    assert not [
        k for s, e, k in contrast.highlights("소유권이전 2021년 제외대상", TODAY) if k in ("qty", "conj")
    ]  # '이전'·'제외대상'은 낱말의 일부


def test_foreign_numbers_catch_invented_figures():
    src = "납부기한: 2026. 12. 2. 납부할 세액 금 8,400,000원, 증액은 5% 이내"
    assert contrast.foreign_numbers("12월 2일까지 840만원을 내요. 5%를 넘으면 안 돼요", [src]) == set()
    assert contrast.foreign_numbers("Pay KRW 8,400,000 by Dec 2, 2026", [src]) == set()
    assert contrast.foreign_numbers("1) 12월 2일 2) 8,400,000원", [src]) == set()  # 목록 번호는 내용이 아니다
    assert contrast.foreign_numbers("14일 안에 내야 해요", [src]) == {"14"}
    assert contrast.foreign_numbers("900만원을 내요", [src]) == {"amt:9000000"}
    assert contrast.foreign_numbers("12월 3일까지", [src]) == {"3"}


# ---------------------------------------------------------------- 유형
@pytest.mark.parametrize("s", samples.SAMPLES, ids=lambda s: s.code)
def test_classify_samples(s):
    g = types.classify(T.normalize(samples.render(s.template, TODAY)))
    assert g.code == s.doc_type and g.confidence >= 0.8


def test_classify_unknown_and_hint_override():
    a = engine.analyze("오늘 점심은 김치찌개를 먹었다. 맛있었다. 내일은 비가 온다고 한다.", today=TODAY)
    assert a.doc_type == "unknown" and any("종류" in w for w in a.warnings) and any("짧아요" in w for w in a.warnings)
    b = engine.analyze(
        "납부기한: 2026. 12. 5. 연체료가 붙습니다. 관리비 청구 금액 100,000원", today=TODAY, doc_type="bill"
    )
    assert b.doc_type == "bill" and b.type_confidence == 1.0


# ---------------------------------------------------------------- 가상 예시 7종: 위험 신호와 기한
def codes(a):
    return [f.code for f in a.findings]


def by_code(a):
    return {d.code: d for d in a.deadlines}


def test_lease_sample():
    a = run("lease")
    assert set(codes(a)) == {
        "lease.account_holder",
        "lease.repair_all_tenant",
        "lease.deposit_conditional",
        "lease.early_termination",
        "lease.maintenance",
        "lease.freeze_ok",
    }
    assert [f.severity for f in a.findings] == ["high", "high", "high", "mid", "low", "info"]  # 높은 것부터
    repair = next(f for f in a.findings if f.code == "lease.repair_all_tenant")
    assert (
        repair.quote == "② 시설물의 수리 및 수선은 사유를 불문하고 모두 임차인이 부담한다."
        and a.text[repair.start : repair.end] == repair.quote
    )
    assert repair.basis.startswith("특약 ② (원문) · 민법 제623조") and ("및", "conj") in {
        (repair.quote[s:e], k) for s, e, k in repair.hl
    }
    holder = next(f for f in a.findings if f.code == "lease.account_holder")
    assert "김가상" in holder.explain and "박타인" in holder.explain
    d = by_code(a)
    assert list(d) == [
        "lease.move_in",
        "lease.fixed_date",
        "lease.guarantee",
        "lease.report",
        "lease.renewal",
        "lease.end",
    ]
    move = d["lease.move_in"]  # 원문에 날짜가 그대로 → sourced + 발췌 + 날짜 강조 + 근거 조항
    assert (move.provenance, move.due, move.basis, move.confidence) == (
        "sourced",
        TODAY + timedelta(days=3),
        "특약 ③ (원문)",
        0.9,
    )
    assert move.quote.startswith("③ 임차인은") and [move.quote[s:e] for s, e, _ in move.hl] == ["2026. 11. 28."]
    fixed = d["lease.fixed_date"]  # 원문에 날짜가 없음 → 확인 필요(derived), 발췌 없음
    assert (fixed.provenance, fixed.due, fixed.quote, fixed.expert) == (
        "derived",
        move.due,
        "",
        False,
    ) and "검수 전" in fixed.basis
    g = d["lease.guarantee"]  # 확신 낮음 → 전문가 확인 필요
    assert g.expert and engine.conf_label(g.confidence) == "낮음" and g.provenance == "derived"
    assert d["lease.report"].anchor == {"key": "contract", "label": "계약일", "date": "2026-11-21", "days": 30}
    assert (
        d["lease.renewal"].due == date(2028, 9, 23)
        and d["lease.end"].due == date(2028, 11, 23)
        and d["lease.end"].provenance == "sourced"
    )
    assert "lease.balance" not in d  # 이미 지난 잔금은 할 일이 아니다
    facts = {f.key: f.value for f in a.facts}
    assert (facts["deposit"], facts["rent"]) == ("금 120,000,000원", "금 300,000원")  # 금액은 원문 표기 그대로


def test_registry_sample():
    a = run("registry")
    assert codes(a) == ["registry.seizure", "registry.mortgage", "registry.old_copy", "registry.owner"]
    m = a.findings[1]
    assert "2건" in m.title and "1억 3,200만원" in m.title and m.basis.startswith("을구 1번 (원문)") and m.more == 1
    assert "12일" in a.findings[2].title and "김가상" in a.findings[3].title
    assert a.deadlines == []  # 등기부의 옛 날짜는 기한이 아니다


def test_registry_ignores_cancelled_mortgage():
    text = (
        "등기사항전부증명서\n【 갑 구 】\n순위번호 1 소유권보존 소유자 김가상\n【 을 구 】\n"
        "순위번호 1 근저당권설정 채권최고액 금96,000,000원\n순위번호 2 1번근저당권설정등기말소 2024년2월1일 해지\n"
    )
    assert "registry.mortgage" not in codes(engine.analyze(text, today=TODAY))


def test_special_terms_sample():
    a = run("special")
    assert set(codes(a)) == {
        "lease.renewal_waiver",
        "lease.strict_default",
        "lease.rent_increase",
        "lease.restore_broad",
        "lease.liability_waiver",
        "lease.freeze_missing",
        "lease.direct_deal",
    }
    assert "10%" in next(f for f in a.findings if f.code == "lease.rent_increase").title
    missing = next(f for f in a.findings if f.code == "lease.freeze_missing")
    assert missing.quote == "" and engine.conf_label(missing.confidence) == "낮음"  # 없어서 생긴 신호는 확신도 낮음
    d = by_code(a)
    move = d["lease.move_in"]  # 입주일(12/1) + 14일
    assert (
        (move.provenance, move.due) == ("derived", date(2026, 12, 15))
        and move.anchor
        and move.anchor["key"] == "move_in"
    )
    assert "lease.guarantee" not in d  # 보증금이 작은 월세에는 권하지 않는다


def test_vat_notice_sample():
    a = run("vat")
    assert codes(a) == ["tax.late_penalty", "tax.objection"]
    pay = by_code(a)["tax.pay"]
    assert (pay.title, pay.provenance, pay.due) == ("부가가치세 납부 (고지서)", "sourced", TODAY + timedelta(days=10))
    assert pay.basis == "고지서의 납부기한 (원문)" and "금 1,250,000원" in pay.note and pay.place.startswith("홈택스")
    assert len(a.deadlines) == 1  # '90일 이내' 불복 기간은 받은 날을 몰라 기한으로 만들지 않는다


def test_official_letter_sample():
    a = run("letter")
    assert codes(a) == ["letter.no_reply", "letter.amount", "letter.docs"]
    assert "840만원" in a.findings[1].title and a.findings[0].expert
    docs = a.findings[2]
    assert {(docs.quote[s:e], k) for s, e, k in docs.hl} >= {(",", "comma"), ("및", "conj")}
    (reply,) = a.deadlines
    assert (reply.title, reply.provenance, reply.due, reply.expert) == (
        "가상세무서 소명자료 회신",
        "sourced",
        TODAY + timedelta(days=7),
        True,
    )
    assert reply.place == "홈택스, 우편 또는 방문" and "소득세과-2026-0000" in reply.note
    assert (
        reply.basis == "공문 3번 (원문)" and a.findings[0].basis == "공문 6번 (원문)"
    )  # 조항 이름만 봐도 어느 문서인지


def test_labor_contract_sample():
    a = run("labor")
    assert set(codes(a)) == {
        "labor.penalty_clause",
        "labor.min_wage",
        "labor.weekly_hours",
        "labor.probation_pay",
        "labor.inclusive_wage",
        "labor.missing_required",
    }
    assert "휴게시간 · 연차유급휴가" in next(f for f in a.findings if f.code == "labor.missing_required").title
    assert "54" in next(f for f in a.findings if f.code == "labor.weekly_hours").title
    d = by_code(a)
    start = TODAY + timedelta(days=2)
    assert d["labor.deliver"].due == start and d["labor.insurance"].due == date(2026, 12, 15)
    assert all(x.provenance == "derived" and "검수 전" in x.basis for x in d.values())


def test_grant_notice_sample():
    a = run("grant")
    assert codes(a) == [
        "grant.exclusions",
        "grant.numeric",
        "grant.first_come",
        "grant.clawback",
        "grant.self_pay",
        "grant.docs",
    ]
    assert "4가지" in a.findings[0].title and "3개" in a.findings[1].title
    num = a.findings[1]
    assert {(num.quote[s:e], k) for s, e, k in num.hl} >= {("이상", "qty"), ("미만", "qty"), ("이하", "qty")}
    (apply,) = a.deadlines
    assert (
        (apply.provenance, apply.due) == ("sourced", TODAY + timedelta(days=20))
        and "18:00" in apply.note
        and "예산" in apply.note
    )


# ---------------------------------------------------------------- 출처 유형·경계
def test_computed_deadline_from_rule_in_text():
    text = (
        "주택 임대차계약서\n임대인 김가상과 임차인 이예시. 보증금 금 10,000,000원.\n"
        "제3조 임차인은 계약일로부터 30일 이내에 잔금을 지급한다.\n\n2026. 11. 20.\n임대인 김가상"
    )
    a = engine.analyze(text, today=TODAY)
    d = next(x for x in a.deadlines if x.code.startswith("gen.rule"))
    assert (d.provenance, d.title, d.due) == ("computed", "잔금 지급", date(2026, 12, 21))  # 12/20(일) → 월요일
    assert [d.quote[s:e] for s, e, _ in d.hl] == ["30일 이내"] and engine.conf_label(d.confidence) == "보통"
    assert d.anchor == {"key": "contract", "label": "계약일", "date": "2026-11-20", "days": 30}


def test_old_contract_drops_stale_deadlines():
    old = date(2024, 3, 1)
    text = samples.render(samples.BY_CODE["special"].template, old)
    a = engine.analyze(text, today=TODAY)
    assert a.deadlines == []  # 2년 전 계약의 전입신고는 할 일이 아니다
    assert "lease.renewal_waiver" in codes(a)  # 위험 신호는 그대로 짚는다


def test_plain_lease_has_no_high_risk():
    text = (
        "주택임대차계약서\n임대인 김가상과 임차인 이예시는 계약을 체결한다. 개업공인중개사 가상부동산.\n"
        "제1조 보증금 금 50,000,000원, 차임 월 금 400,000원, 관리비 월 금 50,000원으로 한다.\n"
        "제2조(임대차기간) 임대차기간은 2026. 12. 1.부터 2028. 11. 30.까지로 한다.\n"
        "제5조 임차인이 2기의 차임액에 달하도록 연체한 때에는 임대인은 계약을 해지할 수 있다.\n"
        "[특약사항]\n1. 임대인은 잔금일 다음 날까지 근저당권을 새로 설정하지 않는다.\n"
    )
    a = engine.analyze(text, today=TODAY)
    assert [f for f in a.findings if f.severity in ("high", "mid")] == []
    assert codes(a) == ["lease.freeze_ok"]


def test_english_rendering_and_levels():
    en = run("special", lang="en")
    f = next(x for x in en.findings if x.code == "lease.renewal_waiver")
    assert f.title == "A clause says you give up your right to renew" and "Found" in en.summary
    assert next(d for d in en.deadlines if d.code == "lease.move_in").title == "Move-in registration"
    easy, detail = run("special"), run("special", level="detail")
    e, d = (next(x for x in a.findings if x.code == "lease.renewal_waiver") for a in (easy, detail))
    assert d.explain.startswith(e.explain) and len(d.explain) > len(e.explain)  # 자세히 = 쉬운 설명 + 이유·예외


def test_recompute_and_samples_render():
    assert deadlines.recompute({"key": "move_in", "days": 14}, date(2026, 12, 1)) == date(2026, 12, 15)
    assert deadlines.recompute({"key": "term_end", "months": -2}, date(2028, 11, 23)) == date(2028, 9, 23)
    assert deadlines.recompute({"key": "start", "rule": "next_month_15"}, date(2026, 12, 20)) == date(2027, 1, 15)
    assert deadlines.recompute({"key": "start", "days": 0}, date(2026, 12, 20)) == date(2026, 12, 20)
    assert deadlines.recompute({"key": "x"}, date(2026, 12, 20)) is None
    assert samples.render("{+3} / {-1k} / {+0c}", TODAY) == "2026. 11. 28. / 2026년 11월 24일 / 2026년11월25일"
    assert all("가상 예시" in s.template for s in samples.SAMPLES) and len(samples.SAMPLES) == 7


# ---------------------------------------------------------------- 시즌 달력 (사업주 B)
def test_season_calendar():
    items = season.upcoming(TODAY)
    assert [(i.code, i.due) for i in items[:2]] == [
        ("income_tax_mid-2026-11", date(2026, 11, 30)),
        ("withholding-2026-12", date(2026, 12, 10)),
    ]
    assert season.label(TODAY, items) == "11월 신고 시즌"
    jan = season.upcoming(date(2026, 1, 2), 40)
    assert ("vat_final-2026-01", date(2026, 1, 26)) in [(i.code, i.due) for i in jan]  # 1/25(일) → 월요일
    assert ("withholding-2026-01", date(2026, 1, 12)) in [(i.code, i.due) for i in jan]  # 1/10(토) → 월요일
    assert (
        season.label(date(2026, 8, 20), season.upcoming(date(2026, 8, 20))) is None
    )  # 매월 일정만 있으면 시즌이 아니다
    assert season.moving_season(date(2026, 2, 10)) and season.moving_season(TODAY) is None
