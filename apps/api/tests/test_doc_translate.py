"""발췌 번역 (유저테스트 R4 '원문과 번역을 함께', ADR-019, 부록 v1.9).

검증기(quote_tr)는 두 쪽으로 맞춘다 — 맞는 번역(예시 서류 93문장 × 여러 날짜)은 하나도 버리지 않고,
그 문장들을 일부러 틀리게 만든 번역(부정 빼기 · 날짜 · 금액 · 숫자 · 옮기지 않음 · 부정 넣기)은 모두 버린다.
API는 저장·기록하지 않고(발췌는 원문이다), 점검과 다른 한도를 쓴다."""

import json
import logging
import re
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.ai.llm import LLMError
from app.db import get_sessionmaker
from app.docs import contrast, quote_tr, sample_tr, samples
from app.docs import text as T
from app.models import Deadline, DocFinding, Document, Event
from app.services import budget, deadline_service
from app.settings import get_settings
from tests.helpers import walk

# 한 해 넘게 · 달·해가 바뀌는 날 · 윤년(2028-02-29 앞뒤)까지
DAYS = [date(2025, 10, 1) + timedelta(days=k) for k in range(0, 440, 9)] + [date(2027, 12, 31), date(2028, 2, 28)]


def trial() -> dict:
    return {"X-Trial-Token": str(uuid.uuid4())}


def segs(code: str, d: date) -> list[str]:
    return [g.text for g in T.segments(T.normalize(samples.render(samples.BY_CODE[code].template, d)))]


def corpus(d: date = date(2026, 11, 29)) -> list[tuple[str, str]]:
    out = []
    for s in samples.SAMPLES:
        for g in segs(s.code, d):
            en = sample_tr.lookup(g)
            assert en is not None, g
            out.append((g, en))
    return out


# ---------------------------------------------------------------- 예시 서류의 미리 둔 번역
def test_sample_table_matches_the_engine_segments_on_every_day():
    """표의 한국어 조각 = 엔진이 나눈 조각 (예시 서류를 고치고 표를 안 고치면 여기서 깨진다)."""
    assert sum(len(rows) for rows in sample_tr.SAMPLE_TR.values()) == 93
    assert set(sample_tr.SAMPLE_TR) == {s.code for s in samples.SAMPLES}
    for d in DAYS:
        for s in samples.SAMPLES:
            rows = sample_tr.SAMPLE_TR[s.code]
            got = segs(s.code, d)
            assert got == [samples.render(ko, d) for ko, _ in rows], (s.code, d)
            for g, (_, en) in zip(got, rows, strict=True):
                assert sample_tr.lookup(g) == sample_tr.render_en(en, d)


def test_every_prepared_translation_passes_the_check_on_every_day():
    """맞는 번역을 버리지 않는다 (거짓 거부 0)."""
    for d in DAYS:
        for g, en in corpus(d):
            assert quote_tr.check(g, en, "en") is None, (d, g, en)
            spans = quote_tr.highlights(g, en, "en")
            assert all(0 <= a < b <= len(en) for a, b, _ in spans)
            assert all(spans[i][1] <= spans[i + 1][0] for i in range(len(spans) - 1))  # 겹치지 않는다


def test_lookup_reads_the_date_from_the_quote_not_today():
    """어제 넣은 예시 서류·기한 탭의 발췌도 같은 번역 — 날짜는 발췌에 적힌 날짜."""
    q = samples.render("③ 임차인은 {+3}까지 전입신고를 마친다.", date(2027, 2, 26))
    assert q == "③ 임차인은 2027. 3. 1.까지 전입신고를 마친다."
    assert sample_tr.lookup(q) == "③ The tenant completes the move-in report (jeonip singo) by 2027-03-01."
    reg = samples.render("열람일시 : {-12c} 14시02분05초", date(2026, 1, 5))
    assert sample_tr.lookup(reg) == "Viewed at: 2025-12-24 14:02:05"
    assert sample_tr.lookup("③ 임차인은 2026. 13. 40.까지 전입신고를 마친다.") is None  # 없는 날짜
    assert sample_tr.lookup("③ 임차인은 2026. 12. 2.까지 전입신고를 마친다. 덧붙임") is None  # 조각이 아니다
    assert sample_tr.lookup("임차인은 성실히 거주한다.") is None


# ---------------------------------------------------------------- 검증기: 틀린 번역은 모두 버린다
_NEG_OUT = ((r"\bnot\s+", ""), (r"n't\b", ""), (r"\bwithout\b", "with"), (r"\bprohibited\b", "allowed"))


def _mutations(src: str, tr: str):
    """(종류, 틀린 번역) — 예시 서류의 맞는 번역을 일부러 틀리게 만든다."""
    if quote_tr.KO_NEG.search(src):
        t2 = tr
        for a, b in _NEG_OUT:
            t2 = re.sub(a, b, t2)
        if t2 != tr:
            yield "drop_negation", t2
    m = re.search(r"(?<![\d-])((?:19|20)\d{2})-(\d{2})-(\d{2})(?![\d-])", tr)
    if m:
        nd = date(int(m.group(1)), int(m.group(2)), int(m.group(3))) + timedelta(days=1)
        yield "date_plus_one", tr[: m.start()] + nd.isoformat() + tr[m.end() :]
    m = re.search(r"KRW (\d{1,3}(?:,\d{3})+)", tr)
    if m:
        v = int(m.group(1).replace(",", ""))
        yield "amount_x10", tr[: m.start(1)] + f"{v * 10:,}" + tr[m.end(1) :]
        yield "amount_plus_1000", tr[: m.start(1)] + f"{v + 1000:,}" + tr[m.end(1) :]
    if "7" not in contrast.number_tokens(src, loose=True):
        yield "stray_number", tr + " within 7 days"
    m = re.search(r"\d{2,}", tr)
    if m and contrast.number_tokens(src):
        t2 = tr[: m.start()] + tr[m.end() :]
        if contrast.number_tokens(quote_tr.normalize_tr(t2)[0], loose=True) != contrast.number_tokens(
            quote_tr.normalize_tr(tr)[0], loose=True
        ):
            yield "drop_number", t2
    if re.search("[가-힣]", src):
        yield "korean_unchanged", src
        if not quote_tr._KO_NEG_WIDE.search(src):
            t2 = re.sub(r"\b(is|are|may|shall|will)\b", r"\1 not", tr, count=1)
            if t2 != tr:
                yield "add_negation", t2


def test_every_mutation_of_a_good_translation_is_rejected():
    seen: dict[str, int] = {}
    for src, tr in corpus():
        for kind, bad in _mutations(src, tr):
            seen[kind] = seen.get(kind, 0) + 1
            assert quote_tr.check(src, bad, "en") is not None, (kind, src, bad)
    # 종류마다 충분히 시험했다
    assert seen["drop_negation"] >= 8 and seen["date_plus_one"] >= 15 and seen["amount_x10"] >= 12
    assert seen["stray_number"] >= 80 and seen["drop_number"] >= 30 and seen["korean_unchanged"] >= 85
    assert seen["add_negation"] >= 10


@pytest.mark.parametrize(
    ("src", "tr", "lang", "want"),
    [
        # 시각: 오전·오후를 풀어서 맞춘다
        ("근무시간은 오후 3시부터", "Working hours start at 3 p.m.", "en", None),
        ("근무시간은 오후 3시부터", "Working hours start at 15:00", "en", None),
        ("근무시간은 3시부터", "Working hours start at 3 p.m.", "en", None),
        ("근무시간은 19시까지", "until 7 p.m.", "en", None),
        ("근무시간은 19시까지", "until 8 p.m.", "en", "numbers_missing"),
        # 번호: ① 은 1
        ("① 임차인은 전입신고를 한다", "(1) The tenant files the move-in report", "en", None),
        # 날짜: 범위의 뒤쪽(연도 없음) · 월/일 · 달 이름 · 年月日 · ngày … tháng
        ("2026. 11. 20. ~ 12. 5. 18:00까지 신청", "Apply from 2026-11-20 to 2026-12-05 18:00", "en", None),
        ("2026. 11. 20. ~ 12. 5. 18:00까지 신청", "Apply from 2026-11-20 to 2026-12-06 18:00", "en", "dates"),
        ("11/25까지 제출하세요", "Submit by 11/25", "en", None),
        ("11/25까지 제출하세요", "Submit by November 25", "en", None),
        ("11/25까지 제출하세요", "Submit by 25/11", "en", "dates"),
        (
            "보증금의 2분의 1을 먼저 낸다",
            "First pay 1/2 of the deposit",
            "en",
            None,
        ),  # 분수 — 원문에 날짜가 없으면 날짜로 읽지 않는다
        ("보증금의 2분의 1을 먼저 낸다", "First pay 1/3 of the deposit", "en", "numbers_missing"),  # 원문의 2가 없다
        ("2026년 12월 2일까지 제출", "请在2026年12月2日之前提交", "zh", None),
        ("2026년 12월 2일까지 제출", "Nộp trước ngày 2 tháng 12 năm 2026", "vi", None),
        ("2026년 12월 2일까지 제출", "2026年12月3日までに提出", "ja", "dates"),
        ("③ 임차인은 12월 2일까지 신고한다.", "③ The tenant reports by December 2.", "en", None),
        (
            "③ 임차인은 12월 2일까지 신고한다.",
            "③ The tenant reports by 2026-12-02.",
            "en",
            "numbers_foreign",
        ),  # 연도를 지어 붙임
        (
            "2024년2월1일 제2345호 2024년2월1일",
            "2024-02-02 No. 2345 2024-02-01",
            "en",
            "dates",
        ),  # 같은 날짜 둘 중 하나만 바꿈
        # 금액: 값으로
        ("보증금 1억 2천만원", "Deposit KRW 120,000,000", "en", None),
        ("보증금 1억 2천만원", "Deposit KRW 12,000,000", "en", "numbers_missing"),
        ("보증금 300만원", "Deposit 3 million won", "en", "numbers_missing"),  # 낱말로 바꾼 금액은 대조할 수 없다
        # 부정
        (
            "임대인은 설정하지 않는다",
            "The landlord shall create it no later than the due date",
            "en",
            "negation_dropped",
        ),
        ("6. 위 기한까지 제출하지 아니하거나", "6. If you submit it by the deadline above", "en", "negation_dropped"),
        ("관리비는 별도로 한다", "Maintenance fees are not included", "en", "negation_added"),
        ("직인 생략", "Official seal not affixed", "en", None),  # 생략은 부정에 준한다
        ("잘못한 경우 배상한다", "In case of fault, compensation is paid", "en", None),  # 잘못 ≠ 못하
        ("불가피한 사유가 있으면", "If there is an unavoidable reason", "en", None),  # 불가피 ≠ 불가
        ("임금지급일은 매월 10일", "Payday is the 10th of every month", "en", None),  # 임금지급 ≠ 금지
        ("제1234호 소유자", "No. 1234 Owner", "en", None),  # 'No.'는 부정이 아니다
        ("흡연을 금지한다", "吸烟", "zh", "negation_dropped"),
        ("흡연을 금지한다", "禁止吸烟", "zh", None),
        # 옮기지 않음 · 길이
        ("임차인은 보증금을 낸다", "임차인은 보증금을 낸다", "en", "untranslated"),
        ("임차인은 보증금을 낸다", "The tenant pays the deposit", "zh", "untranslated"),  # 그 언어의 글자가 없다
        ("임차인은 보증금을 낸다", "", "en", "empty"),
        ("임차인은 보증금을 낸다", "The tenant pays. " * 20, "en", "length"),
    ],
)
def test_check_edge_cases(src, tr, lang, want):
    assert quote_tr.check(src, tr, lang) == want


def test_highlights_mark_the_same_things_as_the_original():
    src = "제1조(보증금과 차임) 보증금 금 120,000,000원, 차임 월 금 300,000원(매월 25일 지급)으로 한다."
    en = sample_tr.lookup(src)
    marks = [(en[a:b], k) for a, b, k in quote_tr.highlights(src, en, "en")]
    assert marks == [("KRW 120,000,000", "amount"), ("KRW 300,000", "amount")]
    src = "① 임대인은 잔금 지급일 다음 날까지 임차주택에 근저당권 등 새로운 권리를 설정하지 않는다."
    en = sample_tr.lookup(src)
    assert [(en[a:b], k) for a, b, k in quote_tr.highlights(src, en, "en")] == [("not", "neg")]
    q = samples.render("③ 임차인은 {+3}까지 전입신고를 마친다.", date(2026, 11, 29))
    en = sample_tr.lookup(q)
    assert [(en[a:b], k) for a, b, k in quote_tr.highlights(q, en, "en")] == [("2026-12-02", "date")]
    assert quote_tr.clean(' [3] "The tenant pays."  ') == "The tenant pays."


# ---------------------------------------------------------------- API
LEASE_Q = "③ 임차인은 {+3}까지 전입신고를 마친다."


def lease_quote() -> str:
    return samples.render(LEASE_Q, deadline_service.today_kst())


async def test_sample_quotes_come_back_without_calling_the_llm(anon, fake_llm):
    q = lease_quote()
    r = await anon.post("/api/docs/translate", json={"lang": "en", "quotes": [q], "doc_type": "lease"}, headers=trial())
    assert r.status_code == 200, r.text
    item = r.json()["data"]["items"][0]
    assert item["ok"] is True and item["by"] == "sample" and item["reason"] == "ok"
    assert item["text"].startswith("③ The tenant completes the move-in report") and item["hl"][0][2] == "date"
    assert fake_llm.calls == 0


PII_QUOTE = (
    "담당자에게 010-1234-5678로 연락하고 2026. 12. 9.까지 금 1,250,000원을 내야 하며, 기한을 넘기면 다시 알리지 않는다."
)


async def test_llm_translations_are_checked_one_by_one(client, fake_llm):
    quotes = [
        PII_QUOTE,
        "2. 해명 대상: 차이 금 8,400,000원",
        "임차인은 계약갱신요구권을 행사하지 않기로 한다.",
        "관리비는 임차인이 부담한다.",
    ]

    def responder(name, prompt):
        assert name == "doc_quote_tr"
        assert "010-****-5678" in prompt and "1234" not in prompt  # 가린 발췌만 보낸다
        assert "[1] " in prompt and "[4] " in prompt and "English" in prompt
        return {
            "items": [
                {
                    "i": 1,
                    "tr": "[1] Contact the person in charge at 010-****-5678 and pay KRW 1,250,000 by 2026-12-09; "
                    "if you miss the deadline, you will not be notified again.",
                },
                {"i": 2, "tr": "2. Subject of explanation: a difference of KRW 9,400,000"},  # 금액이 다르다
                {"i": 3, "tr": "The tenant agrees to exercise the right to request renewal."},  # 부정이 빠졌다
                # 4번은 빠뜨렸다
            ]
        }

    fake_llm.responder = responder
    r = await client.post("/api/docs/translate", json={"lang": "en", "quotes": quotes, "doc_type": "lease"})
    assert r.status_code == 200, r.text
    items = r.json()["data"]["items"]
    assert [(x["ok"], x["reason"], x["by"]) for x in items] == [
        (True, "ok", "llm"),
        (False, "mismatch", "llm"),
        (False, "mismatch", "llm"),
        (False, "failed", "llm"),
    ]
    assert items[0]["text"].startswith("Contact the person in charge")  # 줄 번호 [1] 은 걷어 낸다
    kinds = {k for _, _, k in items[0]["hl"]}
    assert kinds == {"date", "amount", "neg"}
    assert all(x["text"] is None for x in items[1:])  # 버린 번역은 내보내지 않는다
    assert fake_llm.calls == 1  # 한 번에 묶어 부른다


async def test_llm_failure_and_ai_off_leave_the_original_only(client, fake_llm, monkeypatch):
    fake_llm.responder = lambda name, prompt: LLMError("boom")
    r = await client.post("/api/docs/translate", json={"lang": "vi", "quotes": [PII_QUOTE]})
    assert r.json()["data"]["items"][0] == {"ok": False, "text": None, "hl": [], "reason": "failed", "by": "llm"}
    fake_llm.enabled = False
    r = await client.post("/api/docs/translate", json={"lang": "en", "quotes": [PII_QUOTE, lease_quote()]})
    items = r.json()["data"]["items"]
    assert [(x["reason"], x["by"]) for x in items] == [("off", "none"), ("ok", "sample")]  # 예시 서류는 AI 없이도
    fake_llm.enabled = True
    calls = fake_llm.calls

    async def over(_db):
        return True

    monkeypatch.setattr(budget, "exceeded", over)  # 예산 초과(LOS-6) → LLM을 부르지 않는다
    r = await client.post("/api/docs/translate", json={"lang": "ja", "quotes": [PII_QUOTE]})
    assert r.json()["data"]["items"][0]["reason"] == "off" and fake_llm.calls == calls


async def test_translate_stores_nothing_and_logs_no_text(client, fake_llm, caplog):
    secret = "임차인 홍비밀은 비밀특약에 따라 2026. 12. 9.까지 금 777,000원을 낸다."
    fake_llm.responder = lambda name, prompt: {
        "items": [{"i": 1, "tr": "Tenant Hong Bi-mil pays KRW 777,000 by 2026-12-09 under the secret clause."}]
    }
    async with get_sessionmaker()() as db:
        before = [
            (await db.execute(select(func.count()).select_from(m))).scalar() for m in (Document, DocFinding, Deadline)
        ]
    caplog.set_level(logging.INFO)
    r = await client.post("/api/docs/translate", json={"lang": "en", "quotes": [secret]})
    assert r.json()["data"]["items"][0]["ok"] is True
    async with get_sessionmaker()() as db:
        after = [
            (await db.execute(select(func.count()).select_from(m))).scalar() for m in (Document, DocFinding, Deadline)
        ]
        ev = (
            await db.execute(
                select(Event)
                .where(Event.user_id == client.user["id"], Event.name == "doc_translated")
                .order_by(Event.id.desc())
                .limit(1)
            )
        ).scalar_one()
    assert after == before  # 서버에 남기지 않는다
    assert ev.props == {"lang": "en", "n": 1, "ok": 1, "sample": 0, "mismatch": 0, "failed": 0, "off": 0}
    assert all(not (isinstance(v, str) and len(v) > 8) for _, v in walk(ev.props))
    logged = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "doc_translate" in logged
    for word in ("홍비밀", "비밀특약", "777,000", "Hong", "secret clause"):
        assert word not in logged  # 발췌·번역의 글은 로그에도 없다


async def test_translate_validation(client, anon, monkeypatch):
    ok = {"lang": "en", "quotes": ["임차인은 보증금을 낸다."]}
    no_auth = {"Authorization": ""}  # client 픽스처가 붙여 둔 로그인 헤더를 비운다
    assert (
        await anon.post("/api/docs/translate", json=ok, headers=no_auth)
    ).status_code == 401  # 로그인 또는 체험 토큰
    for bad in (
        {"lang": "ko", "quotes": ["임차인은 보증금을 낸다."]},  # 한국어는 번역하지 않는다
        {"lang": "en", "quotes": []},
        {"lang": "en", "quotes": ["가"] * 21},
        {"lang": "en", "quotes": ["가" * 2001]},
        {"lang": "en", "quotes": ["   "]},
    ):
        assert (await client.post("/api/docs/translate", json=bad)).status_code == 422, bad
    monkeypatch.setattr(get_settings(), "DOC_TR_MAX_CHARS", 30)
    r = await client.post("/api/docs/translate", json={"lang": "en", "quotes": ["가" * 20, "나" * 20]})
    assert r.status_code == 413


async def test_translation_has_its_own_limit_so_trial_docs_per_day_stay(anon, fake_llm, monkeypatch):
    """번역 때문에 비회원의 하루 점검 건수가 줄지 않는다 (한도 통이 따로). 예시 서류의 영어는 한도를 세지 않는다."""
    monkeypatch.setattr(get_settings(), "TRIAL_DOCS_PER_DAY", 2)  # 문서 1건 = 규칙 + AI 단계
    monkeypatch.setattr(get_settings(), "TRIAL_TR_PER_DAY", 1)
    fake_llm.responder = lambda name, prompt: {"items": [{"i": 1, "tr": "The tenant pays the deposit."}]}
    h = trial()
    text = samples.render(samples.BY_CODE["vat"].template, deadline_service.today_kst())
    body = {"text": text, "lang": "en"}
    assert (await anon.post("/api/docs/analyze", json=body, headers=h)).status_code == 200
    tr = {"lang": "en", "quotes": ["임차인은 보증금을 낸다."]}
    assert (await anon.post("/api/docs/translate", json=tr, headers=h)).status_code == 200
    r = await anon.post("/api/docs/translate", json=tr, headers=h)
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"  # 로그인 안내(403)가 아니다
    # 점검(AI 단계)은 그대로 된다
    assert (await anon.post("/api/docs/analyze", json={**body, "llm": True}, headers=h)).status_code == 200
    # 예시 서류의 미리 둔 번역은 LLM을 부르지 않아 한도와 상관없다
    r = await anon.post("/api/docs/translate", json={"lang": "en", "quotes": [lease_quote()]}, headers=h)
    assert r.status_code == 200 and r.json()["data"]["items"][0]["by"] == "sample"


# ---------------------------------------------------------------- 실제 LLM이 옮긴 문장으로 (中文 · Tiếng Việt · 日本語)
# 영어는 미리 둔 번역 93문장으로 맞췄다. 다른 언어는 늘 LLM이 옮기므로, 실제 브리지가 옮긴 예시 서류 문장 20개씩을 기록해 두고
# 그대로는 모두 통과하고(거짓 거부 0) 일부러 틀리게 만들면 버리는지 본다.
LIVE = json.loads(
    (Path(__file__).parent / "fixtures" / "docs" / "quote_tr_llm_20261129.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("lang", ["zh", "vi", "ja"])
def test_real_llm_translations_pass_and_their_mutations_fail(lang):
    rows = LIVE[lang]
    assert len(rows) == 20
    cue = quote_tr.NEG_CUES[lang]
    dropped = 0
    for src, tr in rows:
        assert quote_tr.check(src, tr, lang) is None, (src, tr)
        if quote_tr.KO_NEG.search(src):
            assert quote_tr.check(src, cue.sub("", tr), lang) is not None, ("부정을 뺀 번역", src)
            dropped += 1
        m = re.search(r"(?<![\d-])((?:19|20)\d{2})-(\d{2})-(\d{2})(?![\d-])", tr)
        if m:
            nd = date(int(m.group(1)), int(m.group(2)), int(m.group(3))) + timedelta(days=1)
            assert quote_tr.check(src, tr[: m.start()] + nd.isoformat() + tr[m.end() :], lang) is not None, src
        assert quote_tr.check(src, src, lang) == "untranslated"
    assert dropped >= 5


async def test_sample_only_requests_keep_translating_but_cap_event_rows(anon, fake_llm, monkeypatch):
    """예시 서류의 미리 둔 번역만 묻는 요청은 한도를 세지 않지만, 계측 행은 키마다 시간당 상한까지만 쓴다(/events 와 같게)."""
    from app.services import doc_service, event_service

    monkeypatch.setattr(doc_service, "_SAMPLE_TR_EVENTS_PER_HOUR", 2)
    h = trial()
    for _ in range(4):
        r = await anon.post("/api/docs/translate", json={"lang": "en", "quotes": [lease_quote()]}, headers=h)
        assert r.status_code == 200 and r.json()["data"]["items"][0]["by"] == "sample"
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                select(func.count())
                .select_from(Event)
                .where(Event.name == "doc_translated", Event.anon == event_service.anon_key(h["X-Trial-Token"]))
            )
        ).scalar()
    assert rows == 2 and fake_llm.calls == 0
