"""문서 읽기 API (ADR-015, 부록 v1.5): 서류 넣기(R1) · 점검(R2) — 원문 미저장, 비회원 체험, LLM 인용 검증, 글자 인식, 계측."""

import shutil
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.ai.llm import LLMError
from app.db import get_sessionmaker
from app.docs import rules, samples
from app.models import Deadline, DocFinding, Document, Event
from app.services import deadline_service
from app.settings import get_settings
from tests.helpers import signup, walk

FIX = Path(__file__).parent / "fixtures" / "docs"


def sample(code: str) -> str:
    return samples.render(samples.BY_CODE[code].template, deadline_service.today_kst())


def trial() -> dict:
    return {"X-Trial-Token": str(uuid.uuid4())}


async def analyze(c, code="lease", **kw):
    r = await c.post("/api/docs/analyze", json={"text": sample(code), "sample": code, "source": "sample", **kw})
    assert r.status_code == 200, r.text
    return r.json()["data"]


# ---------------------------------------------------------------- 체험·저장 규칙
async def test_samples_endpoint_lists_seven_fictional_docs(anon):
    r = await anon.get("/api/docs/samples", headers=trial())
    data = r.json()["data"]
    assert [s["code"] for s in data] == ["lease", "registry", "special", "vat", "letter", "labor", "grant"]
    assert all("가상 예시" in s["text"] and "{" not in s["text"] for s in data)  # 날짜 자리표시자가 모두 채워졌다
    assert {s["segment"] for s in data} == {"A", "B"}
    assert (await anon.get("/api/docs/samples")).status_code == 401


async def test_trial_analyze_returns_result_but_stores_nothing(anon):
    async with get_sessionmaker()() as db:
        before = (await db.execute(select(func.count()).select_from(Document))).scalar()
    r = await anon.post(
        "/api/docs/analyze", json={"text": sample("lease"), "sample": "lease", "segment": "A"}, headers=trial()
    )
    d = r.json()["data"]
    assert r.status_code == 200 and d["id"] is None and d["saved"] is False and d["sample"] is True
    assert d["doc_type"] == "lease" and d["doc_type_label"] == "임대차계약서" and d["segment"] == "A"
    assert d["counts"] == {"high": 3, "mid": 1, "low": 1, "info": 1, "deadlines": 6, "ai": 0}
    assert (
        d["text"].startswith("주택임대차표준계약서")
        and "전문 자문" not in d["summary"]
        and "자문이나 대행이 아니" in d["disclaimer"]
    )
    move = d["deadlines"][0]
    assert (move["id"], move["title"], move["dlabel"], move["provenance"], move["conf_label"]) == (
        None,
        "전입신고",
        "D-3",
        "sourced",
        "높음",
    )
    assert move["quote"].startswith("③ 임차인은") and move["basis"] == "특약 ③ (원문)" and move["sample"] is True
    f = d["findings"][1]
    assert d["text"][f["start"] : f["end"]] == f["quote"]  # 발췌 위치 = 원문 위치 (원문 대조 하이라이트)
    async with get_sessionmaker()() as db:
        assert (await db.execute(select(func.count()).select_from(Document))).scalar() == before  # 저장 없음
    assert (await anon.get("/api/docs", headers=trial())).status_code == 401  # 목록·기한은 회원만
    assert (await anon.get("/api/deadlines", headers=trial())).status_code == 401


async def test_member_analyze_stores_results_but_not_the_original(client):
    d = await analyze(client)
    assert (
        isinstance(d["id"], int)
        and d["saved"]
        and d["text_saved"] is False
        and d["title"] == "임대차계약서 (가상 예시)"
    )
    assert d["text"] and all(f["quote"] for f in d["findings"]) and d["deadlines"][0]["quote"]  # 응답에는 발췌가 있다
    assert all(isinstance(x["id"], int) for x in d["findings"] + d["deadlines"])
    async with get_sessionmaker()() as db:
        doc = await db.get(Document, d["id"])
        assert doc.text is None and doc.chars > 500 and doc.sample is True  # 원문은 저장하지 않는다
        fq = (await db.execute(select(DocFinding.quote, DocFinding.hl).where(DocFinding.document_id == doc.id))).all()
        dq = (await db.execute(select(Deadline.quote, Deadline.hl).where(Deadline.document_id == doc.id))).all()
        assert (
            len(fq) == 6 and len(dq) == 6 and all(q is None and hl == [] for q, hl in fq + dq)
        )  # 발췌도 저장하지 않는다
    r = (await client.get(f"/api/docs/{d['id']}")).json()["data"]
    assert (
        r["text"] is None
        and all(f["quote"] is None for f in r["findings"])
        and all(x["quote"] is None for x in r["deadlines"])
    )
    assert [f["title"] for f in r["findings"]] == [f["title"] for f in d["findings"]]  # 결과(설명·근거·확신도)는 남는다
    assert r["deadlines"][0]["basis"] == "특약 ③ (원문)" and r["deadlines"][0]["provenance"] == "sourced"
    (item,) = (await client.get("/api/docs")).json()["data"]
    assert (item["id"], item["high"], item["findings"], item["deadlines"], item["sample"]) == (d["id"], 3, 5, 6, True)
    assert item["next_due"] == d["deadlines"][0]["due_date"]


async def test_save_original_keeps_text_and_quotes(client):
    await client.patch("/api/me/settings", json={"save_original": True})
    d = await analyze(client, "letter")
    assert d["text_saved"] is True
    r = (await client.get(f"/api/docs/{d['id']}")).json()["data"]
    assert r["text"] == d["text"] and r["text_saved"] is True
    f = r["findings"][0]
    assert f["quote"].startswith("6. 위 기한까지") and r["text"][f["start"] : f["end"]] == f["quote"] and f["hl"]
    assert r["deadlines"][0]["quote"] == "3. 제출기한: " + sample("letter").split("3. 제출기한: ")[1].split("\n")[0]
    # 다시 끄고 점검하면 저장돼 있던 원문·발췌도 지운다
    await client.patch("/api/me/settings", json={"save_original": False})
    again = await analyze(client, "letter", doc_id=d["id"])
    assert again["id"] == d["id"] and again["text_saved"] is False
    r = (await client.get(f"/api/docs/{d['id']}")).json()["data"]
    assert r["text"] is None and all(f["quote"] is None for f in r["findings"])


async def test_reanalyze_keeps_what_the_user_did(client):
    d = await analyze(client)
    ids = {x["code"]: x["id"] for x in d["deadlines"]}
    await client.patch(f"/api/deadlines/{ids['lease.fixed_date']}", json={"done": True})
    await client.patch(f"/api/deadlines/{ids['lease.report']}", json={"due_date": "2031-01-02"})
    await client.patch(f"/api/deadlines/{ids['lease.move_in']}", json={"verified": True})
    again = await analyze(client, doc_id=d["id"])
    got = {x["code"]: x for x in again["deadlines"]}
    assert {c: x["id"] for c, x in got.items()} == ids and len(again["findings"]) == 6  # 같은 카드, 중복 없음
    assert got["lease.fixed_date"]["done"] is True and got["lease.move_in"]["verified"] is True
    assert (got["lease.report"]["due_date"], got["lease.report"]["provenance"]) == (
        "2031-01-02",
        "user",
    )  # 고친 날짜는 지킨다
    assert len((await client.get("/api/docs")).json()["data"]) == 1


async def test_delete_removes_findings_and_deadlines(client):
    d = await analyze(client, "vat")
    assert (await client.delete(f"/api/docs/{d['id']}")).status_code == 200
    async with get_sessionmaker()() as db:
        for model, col in ((DocFinding, DocFinding.document_id), (Deadline, Deadline.document_id)):
            assert (await db.execute(select(func.count()).select_from(model).where(col == d["id"]))).scalar() == 0
    assert (await client.get(f"/api/docs/{d['id']}")).status_code == 404
    assert (await client.get("/api/deadlines")).json()["data"]["count"] == 0


# ---------------------------------------------------------------- 서류 용어 ('용어' 탭, ADR-016)
async def test_analyze_returns_terms_found_in_the_document(anon):
    r = await anon.post("/api/docs/analyze", json={"text": sample("lease"), "sample": "lease"}, headers=trial())
    d = r.json()["data"]
    by = {t["term"]: t for t in d["terms"]}
    assert len(d["terms"]) >= 15 and {"임대인", "보증금", "특약", "전입신고", "근저당권", "예금주"} <= set(by)
    assert "확정일자" not in by and "가압류" not in by  # 서류에 없는 말은 싣지 않는다
    t = by["전입신고"]
    assert (t["code"], t["domain"], t["domain_label"], t["count"], t["clause"]) == (
        "lease.move_in_report",
        "lease",
        "임대차",
        1,
        "특약 ③",
    )
    assert "14일" in t["explain"] and t["check"] and t["basis"].startswith("주민등록법")
    assert t["quote"].startswith("③ 임차인은") and [t["quote"][a:b] for a, b, _ in t["hl"]] == ["전입신고"]
    assert [d["text"][a:b] for a, b in t["spans"]] == ["전입신고"]  # 원문에서 보기: 자리 = 원문 위치
    assert len(by["임차인"]["spans"]) == by["임차인"]["count"] > 5
    assert [x["spans"][0][0] for x in d["terms"]] == sorted(x["spans"][0][0] for x in d["terms"])  # 서류에 나온 순서
    assert "terms" not in d["counts"]  # counts 의 계약은 그대로


async def test_terms_follow_language_and_level(anon):
    body = {"text": sample("registry"), "sample": "registry"}
    easy = (await anon.post("/api/docs/analyze", json=body, headers=trial())).json()["data"]["terms"]
    detail = (await anon.post("/api/docs/analyze", json={**body, "level": "detail"}, headers=trial())).json()["data"]
    en = (await anon.post("/api/docs/analyze", json={**body, "lang": "en"}, headers=trial())).json()["data"]["terms"]
    e, dt, x = (next(t for t in ts if t["code"] == "registry.mortgage") for ts in (easy, detail["terms"], en))
    assert dt["explain"].startswith(e["explain"]) and len(dt["explain"]) > len(e["explain"])
    assert x["name"].startswith("Mortgage") and x["term"] == "근저당권" and "lender" in x["explain"]


async def test_member_terms_are_stored_as_results_only(client):
    d = await analyze(client)
    assert len(d["terms"]) >= 15 and all(t["quote"] and t["spans"] for t in d["terms"])  # 응답에는 문장·자리가 있다
    async with get_sessionmaker()() as db:
        doc = await db.get(Document, d["id"])
        assert [sorted(r) for r in doc.terms] == [["clause", "code", "count"]] * len(
            d["terms"]
        )  # 문장은 저장하지 않는다
        assert "전입신고를 마친다" not in str(doc.terms)
    r = (await client.get(f"/api/docs/{d['id']}")).json()["data"]
    assert [(t["code"], t["count"], t["clause"]) for t in r["terms"]] == [
        (t["code"], t["count"], t["clause"]) for t in d["terms"]
    ]
    assert all(
        t["quote"] is None and t["spans"] == [] and t["explain"] for t in r["terms"]
    )  # 뜻풀이는 남고 문장은 없다
    (item,) = (await client.get("/api/docs")).json()["data"]
    assert item["terms"] == len(d["terms"])
    (mine,) = (await client.get("/api/docs/terms")).json()["data"]
    assert (mine["document_id"], mine["title"], mine["sample"]) == (d["id"], "임대차계약서 (가상 예시)", True)
    assert [(t["code"], t["count"]) for t in mine["terms"]] == [(t["code"], t["count"]) for t in d["terms"]]
    # 지우면 내 서류의 용어에서도 빠진다
    await client.delete(f"/api/docs/{d['id']}")
    assert (await client.get("/api/docs/terms")).json()["data"] == []


async def test_saved_original_brings_term_quotes_back(client):
    await client.patch("/api/me/settings", json={"save_original": True})
    d = await analyze(client, "letter")
    r = (await client.get(f"/api/docs/{d['id']}")).json()["data"]
    assert [(t["code"], t["count"], t["quote"], t["spans"]) for t in r["terms"]] == [
        (t["code"], t["count"], t["quote"], t["spans"]) for t in d["terms"]
    ]
    t = next(x for x in r["terms"] if x["code"] == "tax.explain")
    assert r["text"][t["spans"][0][0] : t["spans"][0][1]] == "해명" and t["clause"] == ""


async def test_my_terms_lists_documents_newest_first(client):
    a = await analyze(client, "lease")
    b = await analyze(client, "vat")
    rows = (await client.get("/api/docs/terms")).json()["data"]
    assert [r["document_id"] for r in rows] == [b["id"], a["id"]]
    assert {t["code"] for t in rows[0]["terms"]} >= {"tax.notice", "tax.due", "tax.late_penalty"}


async def test_types_endpoint_lists_checklists_before_any_document(anon):
    """서류를 넣지 않아도 종류별 '서명 전에 볼 것'을 볼 수 있다 — 분석 응답의 checklist 와 같은 문안."""
    r = await anon.get("/api/docs/types", headers=trial())
    g = r.json()["data"]
    assert r.status_code == 200
    codes = ["lease", "registry", "tax_notice", "official_letter", "labor_contract", "grant_notice", "bill"]
    assert [t["code"] for t in g["types"]] == codes
    assert all(len(t["checklist"]) >= 2 and t["label"] and t["label_en"] for t in g["types"])
    assert {t["segment"] for t in g["types"]} == {"A", "B", "AB"}
    lease = next(t for t in g["types"] if t["code"] == "lease")
    assert (lease["label"], lease["label_en"], lease["segment"]) == ("임대차계약서", "Lease contract", "A")
    assert g["rules"] == sum(len(v) for v in rules.RULES.values()) >= 50
    assert (await anon.get("/api/docs/types")).status_code == 401  # 체험 토큰이나 로그인이 있어야 한다


async def test_types_checklist_matches_the_analysis_checklist(anon):
    g = (await anon.get("/api/docs/types", headers=trial())).json()["data"]
    by = {t["code"]: t["checklist"] for t in g["types"]}
    r = await anon.post(
        "/api/docs/analyze", headers=trial(), json={"text": sample("lease"), "sample": "lease", "source": "sample"}
    )
    d = r.json()["data"]
    assert r.status_code == 200 and d["checklist"] == by[d["doc_type"]] == by["lease"]


async def test_glossary_endpoint_serves_the_whole_dictionary(anon):
    r = await anon.get("/api/docs/glossary", headers=trial())
    g = r.json()["data"]
    assert r.status_code == 200 and len(g["terms"]) >= 120
    assert [d["code"] for d in g["domains"]] == ["lease", "registry", "tax", "labor", "grant", "bill", "common"]
    assert sum(d["count"] for d in g["domains"]) == len(g["terms"])
    t = next(x for x in g["terms"] if x["code"] == "registry.mortgage")
    assert (t["term"], t["name"], t["domain_label"]) == ("근저당권", "근저당권", "등기부") and "저당권" in t["aliases"]
    assert t["easy"] and t["detail"] and t["check"] and t["basis"] == "민법 제357조(근저당)"
    en = (await anon.get("/api/docs/glossary?lang=en", headers=trial())).json()["data"]
    t = next(x for x in en["terms"] if x["code"] == "registry.mortgage")
    assert t["name"].startswith("Mortgage") and t["term"] == "근저당권" and t["detail"] == ""
    assert en["domains"][0]["label"] == "Lease"
    assert (await anon.get("/api/docs/glossary")).status_code == 401  # 체험 토큰이나 로그인이 있어야 한다
    assert (await anon.get("/api/docs/terms", headers=trial())).status_code == 401  # 내 서류의 용어는 회원만


async def test_validation_and_ownership(client, anon):
    r = await client.post("/api/docs/analyze", json={"text": "짧은 글"})
    assert r.status_code == 400 and r.json()["error"]["hint"] == "text"
    r = await client.post("/api/docs/analyze", json={"text": "가" * (get_settings().DOC_MAX_CHARS + 1)})
    assert r.status_code == 413
    assert (await client.post("/api/docs/analyze", json={"text": sample("vat"), "lang": "xx"})).status_code == 422
    d = await analyze(client, "vat")
    other = await signup(anon)
    assert (await anon.get(f"/api/docs/{d['id']}", headers=other["headers"])).status_code == 404
    assert (await anon.delete(f"/api/docs/{d['id']}", headers=other["headers"])).status_code == 404
    r = await anon.post("/api/docs/analyze", json={"text": sample("vat"), "doc_id": d["id"]}, headers=other["headers"])
    assert r.status_code == 404
    # 가짜 '샘플' 표시는 받지 않는다 — 본문이 예시와 다르면 sample=False
    r = await client.post("/api/docs/analyze", json={"text": sample("vat") + "\n덧붙인 줄입니다.", "sample": "vat"})
    assert r.json()["data"]["sample"] is False and r.json()["data"]["title"].startswith("세금 고지서·납부서 · ")


async def test_trial_limit_then_login_prompt(anon, monkeypatch):
    monkeypatch.setattr(get_settings(), "TRIAL_DOCS_PER_DAY", 2)
    h = trial()
    for _ in range(2):
        assert (await anon.post("/api/docs/analyze", json={"text": sample("vat")}, headers=h)).status_code == 200
    r = await anon.post("/api/docs/analyze", json={"text": sample("vat")}, headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "TRIAL_EXHAUSTED"


# ---------------------------------------------------------------- LLM 단계: 원문에 없는 것은 버린다
PHONE_TEXT_TAIL = "\n담당 연락처 010-1234-5678, 주민등록번호 900101-1234567"


async def test_llm_review_keeps_verified_and_drops_fabricated(client, fake_llm):
    text = sample("letter") + PHONE_TEXT_TAIL
    good_quote = "5. 제출 방법: 홈택스, 우편 또는 방문"

    def responder(name, prompt):
        assert name == "doc_review"
        return {
            "summary": "세무서가 8,400,000원 차이를 설명하라고 보낸 공문이에요.",
            "explain": [
                {
                    "code": "letter.no_reply",
                    "title": "",
                    "explain": "기한까지 내지 않으면 과세자료대로 세금이 부과될 수 있다고 적혀 있어요.",
                    "action": "",
                },
                {
                    "code": "letter.amount",
                    "title": "",
                    "explain": "차이가 9,900,000원이라고 해요.",
                    "action": "",
                },  # 원문에 없는 금액
                {"code": "nope", "explain": "없는 코드"},
            ],
            "extra": [
                {
                    "quote": good_quote,
                    "title": "내는 방법이 세 가지예요",
                    "why": "홈택스, 우편, 방문 가운데 하나로 낼 수 있어요.",
                    "action": "어느 방법이 빠른지 담당자에게 물어보세요.",
                    "severity": "low",
                },
                {
                    "quote": "제출 방법은 홈택스만 가능하다",
                    "title": "지어낸 문장",
                    "why": "원문에 없음",
                    "severity": "mid",
                },  # 원문에 없는 인용
                {
                    "quote": good_quote,
                    "title": "숫자를 지어냄",
                    "why": "30일 안에 내야 해요.",
                    "severity": "mid",
                },  # 이미 받은 문장
            ],
            "deadlines": [
                {
                    "quote": "문서번호: 소득세과-2026-0000 시행일: 2020. 1. 1.",
                    "title": "지어낸 기한",
                    "date": "2031-05-05",
                },
                {"quote": good_quote, "title": "날짜가 인용에 없음", "date": "2031-05-05"},
            ],
        }

    fake_llm.responder = responder
    r = await client.post("/api/docs/analyze", json={"text": text, "llm": True})
    d = r.json()["data"]
    assert d["llm"]["used"] is True and "버린 항목 4개" in d["llm"]["note"]  # 설명 1 · 인용 1 · 기한 2
    assert d["summary"] == "세무서가 8,400,000원 차이를 설명하라고 보낸 공문이에요."
    by = {f["code"]: f for f in d["findings"]}
    assert by["letter.no_reply"]["ai_note"].startswith(
        "기한까지 내지 않으면"
    )  # 규칙 설명은 그대로, AI 한마디만 덧붙는다
    assert by["letter.no_reply"]["explain"].startswith("답을 안 하거나 늦게 하면")
    assert by["letter.amount"]["ai_note"] == ""  # 원문에 없는 금액이 든 설명은 버린다
    ai = [f for f in d["findings"] if f["origin"] == "ai"]
    assert len(ai) == 1 and d["counts"]["ai"] == 1
    assert (ai[0]["quote"], ai[0]["confidence"], ai[0]["conf_label"], ai[0]["basis"]) == (
        good_quote,
        0.55,
        "보통",
        "공문 5번 (원문)",
    )
    assert len(d["deadlines"]) == 1  # 지어낸 기한은 받지 않는다
    # LLM에 보낸 원문은 개인정보를 가린 것이다
    (name, prompt) = fake_llm.prompts[-1]
    assert "010-1234-5678" not in prompt and "1234567" not in prompt and "010-****-5678" in prompt
    assert "[설명 언어] 한국어" in prompt and "code=letter.no_reply" in prompt and "가상세무서 소명자료 회신" in prompt


async def test_llm_extra_deadline_needs_the_date_in_the_quote(client, fake_llm):
    text = sample("grant") + "\n9. 선정 결과 발표: 2031. 2. 3. 개별 통보"
    fake_llm.responder = lambda name, prompt: {
        "summary": "",
        "explain": [],
        "extra": [],
        "deadlines": [
            {"quote": "9. 선정 결과 발표: 2031. 2. 3. 개별 통보", "title": "선정 결과 발표", "date": "2031-02-03"}
        ],
    }
    d = (await client.post("/api/docs/analyze", json={"text": text, "llm": True})).json()["data"]
    extra = next(x for x in d["deadlines"] if x["code"].startswith("ai.date"))
    assert (extra["title"], extra["due_date"], extra["provenance"], extra["confidence"]) == (
        "선정 결과 발표",
        "2031-02-03",
        "sourced",
        0.7,
    )
    assert [extra["quote"][s:e] for s, e, _ in extra["hl"]] == ["2031. 2. 3."] and "AI가 찾은 기한" in extra["note"]


async def test_llm_failure_falls_back_to_rules(client, fake_llm):
    fake_llm.responder = lambda name, prompt: LLMError("boom")
    d = (await client.post("/api/docs/analyze", json={"text": sample("lease"), "llm": True})).json()["data"]
    assert d["llm"] == {
        "available": True,
        "used": False,
        "note": "AI 설명을 불러오지 못했어요. 규칙으로 찾은 결과만 보여 드려요.",
    }
    assert d["counts"]["high"] == 3 and len(d["deadlines"]) == 6  # 실패해도 계속
    fake_llm.enabled = False
    d = (await client.post("/api/docs/analyze", json={"text": sample("lease"), "llm": True})).json()["data"]
    assert d["llm"]["available"] is False and "꺼져" in d["llm"]["note"]


async def test_other_language_uses_static_english_then_llm_translation(client, fake_llm):
    d = (await client.post("/api/docs/analyze", json={"text": sample("special"), "lang": "en"})).json()["data"]
    f = next(x for x in d["findings"] if x["code"] == "lease.rent_increase")
    assert f["title"] == "Rent can be raised by 10%" and "not legal" in d["disclaimer"] and fake_llm.calls == 0
    fake_llm.responder = lambda name, prompt: {
        "summary": "Hợp đồng thuê nhà với 7 điều khoản đặc biệt.",
        "explain": [
            {
                "code": "lease.rent_increase",
                "title": "Tiền thuê có thể tăng 10%",
                "explain": "Giới hạn là 5%, nhưng câu này ghi 10%.",
                "action": "Hỏi chủ nhà.",
            }
        ],
        "extra": [],
        "deadlines": [],
        "cards": [
            {
                "code": "lease.move_in",
                "title": "Đăng ký chuyển đến",
                "place": "Trung tâm dân cư (주민센터) hoặc 정부24",
                "note": "Trong 14 ngày kể từ ngày chuyển vào.",
            },
            {
                "code": "lease.fixed_date",
                "title": "Đóng dấu ngày xác định",
                "note": "Trong 99 ngày.",
            },  # 없는 숫자 → 버린다
        ],
    }
    d = (await client.post("/api/docs/analyze", json={"text": sample("special"), "lang": "vi", "llm": True})).json()[
        "data"
    ]
    f = next(x for x in d["findings"] if x["code"] == "lease.rent_increase")
    assert (f["title"], f["explain"], f["action"]) == (
        "Tiền thuê có thể tăng 10%",
        "Giới hạn là 5%, nhưng câu này ghi 10%.",
        "Hỏi chủ nhà.",
    )
    prompt = fake_llm.prompts[-1][1]
    assert "[설명 언어] Tiếng Việt" in prompt and "lease.move_in | Move-in registration |" in prompt
    other = next(x for x in d["findings"] if x["code"] == "lease.renewal_waiver")
    assert other["title"].startswith("A clause says")  # LLM이 옮기지 않은 항목은 영어 문안 그대로
    # 기한 카드도 그 언어로 — 숫자가 원문·규칙과 다르면 받지 않는다
    cards = {x["code"]: x for x in d["deadlines"]}
    assert (cards["lease.move_in"]["title"], cards["lease.move_in"]["place"]) == (
        "Đăng ký chuyển đến",
        "Trung tâm dân cư (주민센터) hoặc 정부24",
    )
    assert cards["lease.move_in"]["note"] == "Trong 14 ngày kể từ ngày chuyển vào."
    assert cards["lease.fixed_date"]["title"] == "Get the fixed-date stamp" and "버린 항목 1개" in d["llm"]["note"]


# ---------------------------------------------------------------- 질문 답변 (타이핑·음성)
async def test_qa_answers_only_with_a_verified_quote(client, fake_llm):
    text = sample("letter")
    quote = "6. 위 기한까지 해명자료를 제출하지 아니하거나 해명 내용이 타당하지 아니한 경우에는 과세자료의 내용대로 세금이 부과될 수 있습니다."
    fake_llm.responder = lambda name, prompt: {
        "answer": "기한까지 내지 않으면 과세자료대로 세금이 부과될 수 있어요.",
        "quotes": [quote],
        "unknown": False,
    }
    r = (await client.post("/api/docs/qa", json={"text": text, "question": "안 내면 어떻게 되나요?"})).json()["data"]
    assert r["grounded"] is True and r["by"] == "llm" and r["quotes"][0]["text"] == quote and r["note"] == ""
    assert text[r["quotes"][0]["start"] : r["quotes"][0]["end"]] in text
    # 원문에 없는 인용 → 답을 버리고 관련 원문만
    fake_llm.responder = lambda name, prompt: {
        "answer": "안 내도 괜찮아요.",
        "quotes": ["제출하지 않아도 불이익이 없습니다."],
        "unknown": False,
    }
    r = (await client.post("/api/docs/qa", json={"text": text, "question": "제출기한이 언제인가요?"})).json()["data"]
    assert r["answer"] == "" and r["grounded"] is False and r["by"] == "search" and "관련된 원문만" in r["note"]
    assert any("제출기한" in q["text"] for q in r["quotes"])
    # 원문에 없는 숫자가 든 답 → 버린다
    fake_llm.responder = lambda name, prompt: {"answer": "30일 안에 내면 돼요.", "quotes": [quote], "unknown": False}
    r = (await client.post("/api/docs/qa", json={"text": text, "question": "제출기한이 언제인가요?"})).json()["data"]
    assert r["answer"] == "" and r["grounded"] is False
    # 문서에 답이 없음
    fake_llm.responder = lambda name, prompt: {"answer": "문서에 그 내용은 없어요.", "quotes": [], "unknown": True}
    r = (await client.post("/api/docs/qa", json={"text": text, "question": "세무사 수수료는 얼마인가요?"})).json()[
        "data"
    ]
    assert r["unknown"] is True and r["quotes"] == [] and r["note"] == "문서에서 그 내용을 찾지 못했어요."
    # LLM이 꺼져 있어도 관련 원문은 보여 준다 (실패해도 계속)
    fake_llm.enabled = False
    r = (await client.post("/api/docs/qa", json={"text": text, "question": "제출서류가 뭔가요?"})).json()["data"]
    assert r["by"] == "search" and r["quotes"][0]["text"].startswith("4. 제출서류")
    r = await client.post("/api/docs/qa", json={"text": text, "question": "?"})
    assert r.status_code == 422


# ---------------------------------------------------------------- 글자 인식 (R1 촬영)
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


async def test_extract_unsupported_and_validation(client, monkeypatch):
    r = await client.post("/api/docs/extract", files={"file": ("a.png", PNG, "image/png")})
    assert (
        r.status_code == 501
        and r.json()["error"]["code"] == "OCR_UNSUPPORTED"
        and "붙여넣" in r.json()["error"]["hint"]
    )
    r = await client.post("/api/docs/extract", files={"file": ("a.exe", b"MZ" + b"0" * 64, "image/png")})
    assert (
        r.status_code == 400 and "PDF" in r.json()["error"]["message"]
    )  # 이름·Content-Type 이 아니라 앞머리 바이트로 본다
    assert (await client.post("/api/docs/extract", files={"file": ("a.png", b"", "image/png")})).status_code == 400
    monkeypatch.setattr(get_settings(), "OCR_MAX_BYTES", 32)
    assert (await client.post("/api/docs/extract", files={"file": ("a.png", PNG, "image/png")})).status_code == 413


async def test_extract_with_fake_provider(anon, monkeypatch):
    monkeypatch.setattr(get_settings(), "OCR_PROVIDER", "fake")
    body = "납부기한: 2031. 1. 2. 납부할 세액 금 10,000원".encode()
    r = await anon.post("/api/docs/extract", files={"file": ("p.jpg", body, "image/jpeg")}, headers=trial())
    assert r.status_code == 200 and r.json()["data"] == {
        "text": body.decode(),
        "pages": 1,
        "method": "fake",
        "confidence": 0.9,
        "warnings": [],
    }


needs_tools = pytest.mark.skipif(
    not (shutil.which("tesseract") and shutil.which("pdftotext")),
    reason="tesseract·poppler 가 없는 환경 (개발 컨테이너·CI에는 있다)",
)


@needs_tools
async def test_extract_reads_scan_image_and_text_pdf(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "OCR_PROVIDER", "tesseract")
    r = await client.post(
        "/api/docs/extract", files={"file": ("scan.png", (FIX / "lease_scan.png").read_bytes(), "image/png")}
    )
    d = r.json()["data"]
    assert r.status_code == 200 and d["method"] == "ocr" and d["pages"] == 1 and d["confidence"] > 0.7
    for must in (
        "2030. 3. 18.까지 전입신고",
        "120,000,000원",
        "모두 임차인이 부담한다",
        "새로운 임차인이 구해진 후에 반환",
    ):
        assert must in d["text"]
    # 인식한 글자를 그대로 점검하면 사진에서도 같은 위험 신호와 기한 출처가 나온다
    a = (await client.post("/api/docs/analyze", json={"text": d["text"], "source": "photo"})).json()["data"]
    assert a["doc_type"] == "lease" and {"lease.repair_all_tenant", "lease.deposit_conditional"} <= {
        f["code"] for f in a["findings"]
    }
    assert any(
        x["code"] == "lease.end" and x["due_date"] == "2032-03-03" and x["provenance"] == "sourced"
        for x in a["deadlines"]
    )
    r = await client.post(
        "/api/docs/extract", files={"file": ("doc.pdf", (FIX / "lease_text.pdf").read_bytes(), "application/pdf")}
    )
    d = r.json()["data"]
    assert (
        d["method"] == "pdf_text"
        and d["confidence"] == 0.99
        and "① 임차인은 2030. 3. 18.까지 전입신고를 마친다." in d["text"]
    )


@pytest.mark.skipif(not shutil.which("pdftotext") or not shutil.which("pdfinfo"), reason="poppler 가 없는 환경")
async def test_extract_text_pdf_reads_every_page_and_says_when_it_stops(client, monkeypatch):
    """글자가 든 PDF는 쪽수 제한(글자 인식용 5쪽)에 걸리지 않고 끝까지 읽는다. 다 못 읽으면 그렇다고 알린다."""
    monkeypatch.setattr(get_settings(), "OCR_PROVIDER", "tesseract")
    pdf = (Path(__file__).resolve().parents[3] / "prototype" / "v3" / "fixtures" / "two-pages.pdf").read_bytes()
    send = lambda: client.post("/api/docs/extract", files={"file": ("two.pdf", pdf, "application/pdf")})  # noqa: E731
    d = (await send()).json()["data"]
    assert (d["method"], d["pages"], d["warnings"]) == ("pdf_text", 2, [])
    assert "과세자료 해명 안내" in d["text"] and "납부지연가산세" in d["text"]  # 1쪽(공문)과 2쪽(납부서)
    monkeypatch.setattr(get_settings(), "OCR_MAX_PAGES", 1)  # 글자 인식의 쪽수 제한은 글자 PDF 와 상관없다
    assert (await send()).json()["data"]["pages"] == 2
    monkeypatch.setattr(get_settings(), "OCR_TEXT_MAX_PAGES", 1)
    d = (await send()).json()["data"]
    assert d["pages"] == 1 and d["warnings"] == ["앞에서부터 1쪽까지만 읽었어요 (전체 2쪽)."]
    assert "과세자료 해명 안내" in d["text"] and "납부지연가산세" not in d["text"]


# ---------------------------------------------------------------- 계측 (MVP2)
async def test_term_open_event_is_recorded(client):
    r = await client.post(
        "/api/events", json={"name": "term_open", "props": {"code": "lease.deposit", "from": "doc", "mine": True}}
    )
    assert r.status_code == 200
    async with get_sessionmaker()() as db:
        ev = (
            (await db.execute(select(Event).where(Event.name == "term_open").order_by(Event.id.desc())))
            .scalars()
            .first()
        )
    assert ev is not None and ev.props == {"code": "lease.deposit", "from": "doc", "mine": True}


async def test_usertest_events_are_accepted(client):
    """유저테스트(2026-11-28) 개선이 실제로 쓰이는지 재는 이벤트 — 이름과 코드·개수만 받는다."""
    for name, props in (
        ("privacy_open", {"authed": True}),
        ("how_open", {"doc_type": "lease"}),
        ("guide_open", {"doc_type": "labor_contract"}),
        ("ics_export", {"n": 3}),
        ("term_open", {"code": "lease.deposit", "from": "inline", "mine": True}),
        ("doc_add_open", {"from": "guide"}),
    ):
        assert (await client.post("/api/events", json={"name": name, "props": props})).status_code == 200, name


async def test_events_whitelist_and_no_content(client, anon):
    assert (
        await client.post("/api/events", json={"name": "quote_view", "props": {"code": "lease.move_in"}})
    ).status_code == 200
    assert (await client.post("/api/events", json={"name": "steal_text", "props": {}})).status_code == 400
    assert (await client.post("/api/events", json={"name": "Bad Name"})).status_code == 422
    long = "가" * 500
    await client.post(
        "/api/events", json={"name": "doc_add_open", "props": {"from": long, "nested": {"text": long}, "n": 3}}
    )
    await analyze(client, "vat")
    h = {**trial(), "Authorization": ""}  # client 픽스처가 붙여 둔 로그인 헤더를 비운다 → 비회원
    await anon.post("/api/events", json={"name": "pass_interest", "props": {"plan": "A_once"}}, headers=h)
    async with get_sessionmaker()() as db:
        mine = list(
            (await db.execute(select(Event).where(Event.user_id == client.user["id"]).order_by(Event.id))).scalars()
        )
        anon_ev = (
            await db.execute(select(Event).where(Event.name == "pass_interest").order_by(Event.id.desc()).limit(1))
        ).scalar_one()
    assert [e.name for e in mine] == ["quote_view", "doc_add_open", "doc_analyzed"]
    assert mine[1].props == {"from": "가" * 40, "n": 3}  # 긴 글은 자르고 중첩 값은 버린다
    assert (
        mine[2].props["doc_type"] == "tax_notice" and mine[2].props["deadlines"] == 1 and mine[2].props["saved"] is True
    )
    for e in mine:  # 이벤트에는 문서 내용이 없다
        assert all(not (isinstance(v, str) and len(v) > 40) for _, v in walk(e.props))
    assert anon_ev.user_id is None and len(anon_ev.anon) == 24 and h["X-Trial-Token"] not in anon_ev.anon
