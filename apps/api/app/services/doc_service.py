"""문서 점검 (R1 → R2 → R3, ADR-015): 분석 엔진을 돌리고 결과를 저장·조회한다.

원문 미저장 원칙 (CLAUDE.md 절대 규칙의 문서판)
 - 서버에 남기는 것은 결과뿐이다: 유형·제목·위험 신호의 설명·기한의 날짜·근거·확신도·출처 유형.
 - 문서 전문(documents.text)과 발췌(doc_findings.quote, deadlines.quote)는 users.save_original=true 일 때만 저장한다.
 - 분석 응답에는 원문과 발췌가 함께 나간다 — 화면이 서류를 넣은 기기에 발췌를 보관한다.
 - 비회원 체험은 아무것도 저장하지 않는다.
"""

import json
import logging
from collections import Counter
from datetime import UTC, date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLM
from app.auth_deps import Principal
from app.docs import engine, glossary, rules, samples, types
from app.docs import llm as docs_llm
from app.docs import text as T
from app.errors import api_error
from app.models import Deadline, DocFinding, Document, User
from app.schemas import (
    DeadlineOut,
    DocAnalyzeIn,
    DocGuideOut,
    DocListItem,
    DocOut,
    DocQaIn,
    DocQaOut,
    DocSampleOut,
    DocTermOut,
    DocTermsOut,
    DocTranslateIn,
    DocTranslateOut,
    DocTypeOut,
    FactOut,
    FindingOut,
    GlossaryDomainOut,
    GlossaryOut,
    GlossaryTermOut,
    LlmNote,
    QuoteOut,
    QuoteTrOut,
    TermCountOut,
)
from app.services import budget, deadline_service, event_service, ratelimit
from app.settings import get_settings

log = logging.getLogger("alss.docs")


def sample_list(today: date | None = None) -> list[DocSampleOut]:
    today = today or deadline_service.today_kst()
    return [
        DocSampleOut(
            code=s.code,
            title=s.title,
            doc_type=s.doc_type,
            segment=s.segment,
            hint=s.hint,
            text=samples.render(s.template, today),
        )
        for s in samples.SAMPLES
    ]


def _check_text(raw: str) -> str:
    s = get_settings()
    text = raw.strip()
    if sum(1 for ch in text if ch.isalnum()) < s.DOC_MIN_CHARS:
        raise api_error(400, "VALIDATION_ERROR", "글이 너무 짧아요. 서류 내용을 더 넣어 주세요", "text")
    if len(text) > s.DOC_MAX_CHARS:
        raise api_error(
            413,
            "VALIDATION_ERROR",
            f"글이 너무 길어요 ({s.DOC_MAX_CHARS:,}자 이하). 필요한 쪽만 나눠서 넣어 주세요",
            "text",
        )
    return text


def _finding_out(f: engine.Finding, fid: int | None = None) -> FindingOut:
    return FindingOut(
        id=fid,
        code=f.code,
        severity=f.severity,  # type: ignore[arg-type]
        title=f.title,
        explain=f.explain,
        ai_note=f.ai_note,
        action=f.action,
        basis=f.basis,
        confidence=f.confidence,
        conf_label=engine.conf_label(f.confidence),  # type: ignore[arg-type]
        origin=f.origin,  # type: ignore[arg-type]
        expert=f.expert,
        quote=f.quote or None,
        start=f.start if f.start >= 0 else None,
        end=f.end if f.end >= 0 else None,
        hl=[list(x) for x in f.hl],
        more=f.more,
    )


def _term_out(t: engine.TermOut) -> DocTermOut:
    return DocTermOut(
        code=t.code,
        term=t.term,
        name=t.name,
        domain=t.domain,
        domain_label=glossary.DOMAIN_LABEL.get(t.domain, t.domain),
        explain=t.explain,
        check=t.check,
        basis=t.basis,
        count=t.count,
        clause=t.clause,
        quote=t.quote or None,
        hl=[list(x) for x in t.hl],
        spans=[list(x) for x in t.spans],
    )


def _stored_terms(doc: Document) -> list[DocTermOut]:
    """저장해 둔 결과(코드·횟수·조항)로 용어를 되살린다 — 뜻풀이는 지금의 사전 문안, 문장은 없다(기기가 채운다)."""
    out: list[DocTermOut] = []
    for row in doc.terms or []:
        t = glossary.BY_CODE.get(str(row.get("code", "")))
        if t is None:  # 사전에서 빠진 말
            continue
        name, explain, check = glossary.render(t, doc.lang, doc.level)
        out.append(
            DocTermOut(
                code=t.code,
                term=t.term,
                name=name,
                domain=t.domain,
                domain_label=glossary.DOMAIN_LABEL.get(t.domain, t.domain),
                explain=explain,
                check=check,
                basis=t.basis,
                count=int(row.get("count", 1)),
                clause=str(row.get("clause", "")),
            )
        )
    return out


def guide_out() -> DocGuideOut:
    """문서 유형마다 '서명 전에 볼 것' — 분석 응답의 checklist 와 같은 문안이다 (사람이 쓴 것 · LLM 0회).

    서류를 넣지 않아도 종류를 골라 볼 수 있게 낸다. 문안은 한국어 하나 — 다른 언어는 화면의 사전이 옮긴다."""
    return DocGuideOut(
        types=[
            DocTypeOut(code=t.code, label=t.label, label_en=t.en, segment=t.segment, checklist=list(t.checklist))
            for t in types.TYPES
        ],
        rules=sum(len(rs) for rs in rules.RULES.values()),
    )


def glossary_out(lang: str = "ko") -> GlossaryOut:
    """서류 용어 사전 전체 (사람이 쓴 문안 — LLM 0회)."""
    terms = []
    for t in glossary.TERMS:
        name, easy, check = glossary.render(t, lang, "easy")
        terms.append(
            GlossaryTermOut(
                code=t.code,
                term=t.term,
                name=name,
                domain=t.domain,
                domain_label=glossary.DOMAIN_LABEL[t.domain] if lang == "ko" else glossary.DOMAIN_EN[t.domain],
                easy=easy,
                detail=t.detail if lang == "ko" else "",
                check=check,
                basis=t.basis,
                aliases=list(t.aliases),
            )
        )
    domains = [
        GlossaryDomainOut(
            code=code, label=label if lang == "ko" else en, count=sum(1 for t in glossary.TERMS if t.domain == code)
        )
        for code, label, en in glossary.DOMAINS
    ]
    return GlossaryOut(domains=domains, terms=terms)


async def my_terms(db: AsyncSession, user: User) -> list[DocTermsOut]:
    """내 서류마다 그 서류에 나온 용어 (최근 서류부터). 서버에는 코드·횟수·조항만 있다."""
    docs = (
        await db.execute(select(Document).where(Document.user_id == user.id).order_by(Document.id.desc()).limit(50))
    ).scalars()
    return [
        DocTermsOut(
            document_id=d.id,
            title=d.title,
            doc_type=d.doc_type,
            doc_type_label=types.get(d.doc_type).label,
            sample=d.sample,
            created_at=d.created_at,
            terms=[
                TermCountOut(code=str(r["code"]), count=int(r.get("count", 1)), clause=str(r.get("clause", "")))
                for r in (d.terms or [])
                if str(r.get("code", "")) in glossary.BY_CODE
            ],
        )
        for d in docs
    ]


def _draft_out(d: engine.Deadline, today: date, sample: bool) -> DeadlineOut:
    """저장하지 않은(비회원) 기한 — id 없음."""
    days = (d.due - today).days
    a = d.anchor
    return DeadlineOut(
        code=d.code,
        title=d.title,
        due_date=d.due,
        dday=days,
        dlabel=deadline_service.dlabel(days),
        place=d.place,
        note=d.note,
        basis=d.basis,
        provenance=d.provenance,  # type: ignore[arg-type]
        expert=d.expert,
        confidence=d.confidence,
        conf_label=engine.conf_label(d.confidence),  # type: ignore[arg-type]
        quote=d.quote or None,
        hl=[list(x) for x in d.hl],
        anchor={"key": a["key"], "label": a.get("label", ""), "date": a["date"]} if a and a.get("date") else None,  # type: ignore[arg-type]
        sample=sample,
    )


def _counts(findings: list[FindingOut], deadlines: list[DeadlineOut]) -> dict[str, int]:
    c = {"high": 0, "mid": 0, "low": 0, "info": 0}
    for f in findings:
        c[f.severity] += 1
    c["deadlines"] = len(deadlines)
    c["ai"] = sum(1 for f in findings if f.origin == "ai")
    return c


def _llm_note(llm: LLM, used: bool, asked: bool, note: docs_llm.ReviewNote | None) -> LlmNote:
    if used:
        msg = "AI가 쉬운 설명과 추가 발견을 더했어요. 인용과 숫자는 원문과 대조해 맞는 것만 남겼어요."
        if note and note.rejected:
            msg += f" (원문과 맞지 않아 버린 항목 {note.rejected}개)"
    elif asked and llm.enabled:
        msg = "AI 설명을 불러오지 못했어요. 규칙으로 찾은 결과만 보여 드려요."
    elif asked:
        msg = "이 서버는 AI 설명이 꺼져 있어요. 규칙으로 찾은 결과만 보여 드려요."
    else:
        msg = ""
    return LlmNote(available=llm.enabled, used=used, note=msg)


def _is_sample(code: str | None, text: str, today: date) -> samples.Sample | None:
    s = samples.BY_CODE.get(code or "")
    if s is None:
        return None
    return s if T.normalize(samples.render(s.template, today)) == T.normalize(text) else None


async def analyze(db: AsyncSession, who: Principal, body: DocAnalyzeIn, llm: LLM, today: date | None = None) -> DocOut:
    today = today or deadline_service.today_kst()
    text = _check_text(body.text)
    user = who.user
    doc: Document | None = None
    if body.doc_id is not None:
        if user is None:
            raise api_error(401, "UNAUTHORIZED", "로그인이 필요해요")
        doc = await db.get(Document, body.doc_id)
        if doc is None or doc.user_id != user.id:
            raise api_error(404, "NOT_FOUND", "문서를 찾을 수 없어요")
    doc_type = body.doc_type if body.doc_type in types.BY_CODE else None
    a = engine.analyze(text, today=today, doc_type=doc_type, lang=body.lang, level=body.level)
    usage: dict[str, int] = {}
    note: docs_llm.ReviewNote | None = None
    if body.llm:
        a, note = await docs_llm.review(llm, a, today=today, usage=usage)
        if usage:
            await budget.record(db, usage.get("in", 0), usage.get("out", 0))
    used = bool(note and note.used)
    sample = _is_sample(body.sample, text, today)
    dt = types.get(a.doc_type)
    segment = (user.segment if user and user.segment in ("A", "B") else body.segment) or (
        dt.segment if dt.segment in ("A", "B") else ""
    )
    title = f"{sample.title} (가상 예시)" if sample else f"{dt.label} · {today.month}/{today.day}"
    findings = [_finding_out(f) for f in a.findings]
    terms = [_term_out(t) for t in a.terms]

    if user is None:
        deadlines = [_draft_out(d, today, sample is not None) for d in a.deadlines]
    else:
        keep = bool(user.save_original)
        if doc is None:
            doc = Document(user_id=user.id, doc_type=a.doc_type, title=title, source=body.source)
            db.add(doc)
        doc.doc_type, doc.type_confidence = a.doc_type, a.type_confidence
        doc.lang, doc.level, doc.segment = a.lang, a.level, segment
        doc.summary, doc.checklist, doc.warnings = a.summary, a.checklist, a.warnings
        doc.facts = [{"key": f.key, "label": f.label, "value": f.value} for f in a.facts]
        doc.terms = [{"code": t.code, "count": t.count, "clause": t.clause} for t in a.terms]  # 문장은 넣지 않는다
        doc.text = a.text if keep else None
        doc.chars = len(a.text)
        doc.llm_used = used or (doc.llm_used and not body.llm)
        doc.sample = sample is not None
        doc.updated_at = datetime.now(UTC)
        await db.flush()
        await db.execute(delete(DocFinding).where(DocFinding.document_id == doc.id))
        rows = []
        for i, f in enumerate(a.findings):
            row = DocFinding(
                document_id=doc.id,
                code=f.code,
                severity=f.severity,
                title=f.title,
                explain=f.explain,
                ai_note=f.ai_note,
                action=f.action,
                basis=f.basis,
                confidence=f.confidence,
                origin=f.origin,
                expert=f.expert,
                quote=(f.quote or None) if keep else None,
                hl=[list(x) for x in f.hl] if keep else [],
                more=f.more,
                sort=i,
            )
            db.add(row)
            rows.append(row)
        saved = await _merge_deadlines(db, user, doc, a.deadlines, keep)
        await db.flush()
        for fo, row in zip(findings, rows, strict=True):
            fo.id = row.id
        # 응답에는 방금 뽑은 발췌를 항상 싣는다 (서버에 저장하지 않았더라도 — 화면이 기기에 보관한다)
        quotes = {d.code: d for d in a.deadlines}
        deadlines = []
        for row_d in saved:
            src = quotes.get(row_d.code)
            out = deadline_service.to_out(row_d, today, doc, quote=(src.quote or None) if src else None)
            if src is not None:
                out.hl = [list(x) for x in src.hl]
            deadlines.append(out)
    await event_service.record(
        db,
        who,
        "doc_analyzed",
        {
            "doc_type": a.doc_type,
            "source": body.source,
            "lang": a.lang,
            "level": a.level,
            "llm": used,
            "findings": len(findings),
            "high": sum(1 for f in findings if f.severity == "high"),
            "deadlines": len(deadlines),
            "terms": len(terms),
            "sample": sample is not None,
            "saved": user is not None,
        },
    )
    await db.commit()
    log.info(
        '{"event": "doc_analyze", "type": "%s", "chars": %d, "llm": %s}', a.doc_type, len(a.text), str(used).lower()
    )
    return DocOut(
        id=doc.id if doc else None,
        saved=doc is not None,
        doc_type=a.doc_type,
        doc_type_label=dt.label,
        type_confidence=a.type_confidence,
        type_candidates=[
            {"code": c, "label": types.get(c).label, "score": round(sc, 1)} for c, sc in a.candidates if sc > 0
        ],
        title=doc.title if doc else title,
        source=body.source,
        lang=a.lang,
        level=a.level,
        segment=segment,
        sample=sample is not None,
        summary=a.summary,
        facts=[FactOut(key=f.key, label=f.label, value=f.value) for f in a.facts],
        findings=findings,
        deadlines=deadlines,
        checklist=a.checklist,
        warnings=a.warnings,
        counts=_counts(findings, deadlines),
        terms=terms,
        text=a.text,
        text_saved=bool(doc and doc.text),
        llm=_llm_note(llm, used, body.llm, note),
        disclaimer=engine.DISCLAIMER if a.lang == "ko" else engine.DISCLAIMER_EN,
        created_at=doc.created_at if doc else None,
    )


async def _merge_deadlines(
    db: AsyncSession, user: User, doc: Document, drafts: list[engine.Deadline], keep_quote: bool
) -> list[Deadline]:
    """다시 점검해도 사용자가 해 둔 것(완료·스누즈·확인·직접 고친 날짜)은 지키고 나머지만 새 결과로 바꾼다."""
    existing = {d.code: d for d in (await db.execute(select(Deadline).where(Deadline.document_id == doc.id))).scalars()}
    out: list[Deadline] = []
    seen: set[str] = set()
    for dr in drafts:
        if dr.code in seen:
            continue
        seen.add(dr.code)
        row = existing.get(dr.code)
        if row is None:
            row = Deadline(user_id=user.id, document_id=doc.id, code=dr.code, due_date=dr.due, provenance=dr.provenance)
            db.add(row)
        if row.provenance != "user":  # 사용자가 고친 날짜는 덮어쓰지 않는다
            if row.due_date != dr.due:
                row.verified_at = None
            row.due_date, row.provenance, row.confidence = dr.due, dr.provenance, dr.confidence
            row.anchor = dr.anchor
        row.title, row.place, row.note, row.basis, row.expert = (
            dr.title[:120],
            dr.place[:160],
            dr.note,
            dr.basis,
            dr.expert,
        )
        row.quote = (dr.quote or None) if keep_quote else None
        row.hl = [list(x) for x in dr.hl] if keep_quote else []
        out.append(row)
    for code, row in existing.items():
        if code not in seen:
            if row.done_at is not None or row.provenance == "user":
                out.append(row)  # 사용자가 손댄 기한은 남긴다
            else:
                await db.delete(row)
    return sorted(out, key=lambda d: (d.due_date, d.id or 0))


async def _owned(db: AsyncSession, user: User, doc_id: int) -> Document:
    doc = await db.get(Document, doc_id)
    if doc is None or doc.user_id != user.id:
        raise api_error(404, "NOT_FOUND", "문서를 찾을 수 없어요")
    return doc


async def get(db: AsyncSession, user: User, doc_id: int, llm: LLM) -> DocOut:
    doc = await _owned(db, user, doc_id)
    today = deadline_service.today_kst()
    frows = (
        await db.execute(select(DocFinding).where(DocFinding.document_id == doc.id).order_by(DocFinding.sort))
    ).scalars()
    findings = [
        FindingOut(
            id=f.id,
            code=f.code,
            severity=f.severity,  # type: ignore[arg-type]
            title=f.title,
            explain=f.explain,
            ai_note=f.ai_note,
            action=f.action,
            basis=f.basis,
            confidence=f.confidence,
            conf_label=engine.conf_label(f.confidence),  # type: ignore[arg-type]
            origin=f.origin,  # type: ignore[arg-type]
            expert=f.expert,
            quote=f.quote,
            hl=[list(x) for x in (f.hl or [])],
            more=f.more,
        )
        for f in frows
    ]
    drows = (
        await db.execute(
            select(Deadline).where(Deadline.document_id == doc.id).order_by(Deadline.due_date, Deadline.id)
        )
    ).scalars()
    deadlines = [deadline_service.to_out(d, today, doc) for d in drows]
    dt = types.get(doc.doc_type)
    if doc.text:  # 원문이 있으면 발췌 위치를 다시 찾아 준다 (원문 전체 대조용)
        for f in findings:
            if f.quote:
                i = doc.text.find(f.quote)
                if i >= 0:
                    f.start, f.end = i, i + len(f.quote)
        # 용어도 원문에서 다시 찾는다 (문장·자리까지)
        terms = []
        for h in glossary.find(doc.text, T.segments(doc.text), doc.doc_type):
            name, explain, check = glossary.render(h.term, doc.lang, doc.level)
            terms.append(
                DocTermOut(
                    code=h.term.code,
                    term=h.term.term,
                    name=name,
                    domain=h.term.domain,
                    domain_label=glossary.DOMAIN_LABEL.get(h.term.domain, h.term.domain),
                    explain=explain,
                    check=check,
                    basis=h.term.basis,
                    count=h.count,
                    clause=engine.clause_name(h.seg.clause, doc.doc_type) if h.seg else "",
                    quote=h.seg.text if h.seg else None,
                    hl=[[a0, b0, "term"] for a0, b0 in h.marks],
                    spans=[list(x) for x in h.spans],
                )
            )
    else:
        terms = _stored_terms(doc)
    return DocOut(
        id=doc.id,
        saved=True,
        doc_type=doc.doc_type,
        doc_type_label=dt.label,
        type_confidence=doc.type_confidence,
        title=doc.title,
        source=doc.source,
        lang=doc.lang,
        level=doc.level,
        segment=doc.segment,
        sample=doc.sample,
        summary=doc.summary,
        facts=[FactOut(**f) for f in (doc.facts or [])],
        findings=findings,
        deadlines=deadlines,
        checklist=[str(c) for c in (doc.checklist or [])],
        warnings=[str(w) for w in (doc.warnings or [])],
        counts=_counts(findings, deadlines),
        terms=terms,
        text=doc.text,
        text_saved=bool(doc.text),
        llm=LlmNote(available=llm.enabled, used=doc.llm_used, note=""),
        disclaimer=engine.DISCLAIMER if doc.lang == "ko" else engine.DISCLAIMER_EN,
        created_at=doc.created_at,
    )


async def list_docs(db: AsyncSession, user: User) -> list[DocListItem]:
    docs = list(
        (
            await db.execute(select(Document).where(Document.user_id == user.id).order_by(Document.id.desc()).limit(50))
        ).scalars()
    )
    if not docs:
        return []
    ids = [d.id for d in docs]
    fcount: dict[int, tuple[int, int]] = {}
    for did, sev, n in (
        await db.execute(
            select(DocFinding.document_id, DocFinding.severity, func.count())
            .where(DocFinding.document_id.in_(ids))
            .group_by(DocFinding.document_id, DocFinding.severity)
        )
    ).all():
        high, total = fcount.get(did, (0, 0))
        fcount[did] = (high + (n if sev == "high" else 0), total + (n if sev != "info" else 0))
    dcount: dict[int, tuple[int, date | None]] = {}
    for ddid, n, nxt in (
        await db.execute(
            select(Deadline.document_id, func.count(), func.min(Deadline.due_date))
            .where(Deadline.document_id.in_(ids), Deadline.done_at.is_(None))
            .group_by(Deadline.document_id)
        )
    ).all():
        if ddid is not None:
            dcount[ddid] = (n, nxt)
    return [
        DocListItem(
            id=d.id,
            title=d.title,
            doc_type=d.doc_type,
            doc_type_label=types.get(d.doc_type).label,
            source=d.source,
            sample=d.sample,
            high=fcount.get(d.id, (0, 0))[0],
            findings=fcount.get(d.id, (0, 0))[1],
            deadlines=dcount.get(d.id, (0, None))[0],
            next_due=dcount.get(d.id, (0, None))[1],
            created_at=d.created_at,
            terms=sum(1 for r in (d.terms or []) if str(r.get("code", "")) in glossary.BY_CODE),
        )
        for d in docs
    ]


async def remove(db: AsyncSession, user: User, doc_id: int) -> None:
    doc = await _owned(db, user, doc_id)
    await db.delete(doc)  # 위험 신호·기한은 FK ON DELETE CASCADE
    await db.commit()


async def qa(db: AsyncSession, body: DocQaIn, llm: LLM) -> DocQaOut:
    text = T.normalize(_check_text(body.text))
    doc_type = body.doc_type if body.doc_type in types.BY_CODE else types.classify(text).code
    usage: dict[str, int] = {}
    ans = await docs_llm.answer(
        llm, text, body.question, doc_type=doc_type, lang=body.lang, level=body.level, usage=usage
    )
    if usage:
        await budget.record(db, usage.get("in", 0), usage.get("out", 0))
        await db.commit()
    if ans.grounded:
        note = ""
    elif ans.unknown and ans.by == "llm":
        note = "문서에서 그 내용을 찾지 못했어요."
    elif ans.quotes:
        note = "근거를 확인한 답을 만들지 못해, 질문과 관련된 원문만 보여 드려요."
    else:
        note = "문서에서 관련된 문장을 찾지 못했어요. 보낸 곳이나 전문가에게 직접 물어보세요."
    return DocQaOut(
        answer=ans.answer,
        quotes=[QuoteOut(start=a0, end=b0, text=t) for a0, b0, t in ans.quotes],
        grounded=ans.grounded,
        unknown=ans.unknown,
        by=ans.by,  # type: ignore[arg-type]
        note=note,
    )


# 예시 서류의 미리 둔 번역만 묻는 요청(LLM 0회)은 번역 한도를 세지 않는다 — 계측 기록만 /events 처럼 시간당 상한을 둔다
_SAMPLE_TR_EVENTS_PER_HOUR = 240


def _limit_tr(who: Principal) -> None:
    """발췌 번역의 한도 — 점검(docs)과 다른 통이라 번역 때문에 비회원의 하루 점검 건수가 줄지 않는다."""
    s = get_settings()
    try:
        if who.user is None:
            ratelimit.check("tr_trial", who.key, s.TRIAL_TR_PER_DAY, 86400)
        else:
            ratelimit.check("tr", who.key, s.RATE_TR_PER_HOUR, 3600)
    except ratelimit.RateLimited as e:
        raise api_error(
            429,
            "RATE_LIMITED",
            "번역 요청이 너무 잦아요. 잠시 후 다시 해 주세요",
            headers={"Retry-After": str(e.retry_after)},
        ) from e


async def translate(db: AsyncSession, who: Principal, body: DocTranslateIn, llm: LLM) -> DocTranslateOut:
    """발췌 번역 (유저테스트 R4 '원문과 번역을 함께', ADR-019).

    받은 발췌도 번역도 저장·기록하지 않는다(발췌는 원문이다) — 계측·로그에는 개수와 버린 까닭의 코드만.
    예시 서류의 영어는 미리 둔 번역(LLM 0회 · 한도를 세지 않는다), 그 밖에는 LLM.
    둘 다 숫자·날짜·부정 검증을 통과한 것만 낸다."""
    s = get_settings()
    if sum(len(q) for q in body.quotes) > s.DOC_TR_MAX_CHARS:
        raise api_error(413, "VALIDATION_ERROR", "한 번에 번역할 발췌가 너무 길어요. 나눠서 보내 주세요", "quotes")
    allow = False
    needs_llm = any(docs_llm.prepared_tr(q, body.lang) is None for q in body.quotes)
    if needs_llm:
        _limit_tr(who)
        allow = llm.enabled and not await budget.exceeded(db)
    usage: dict[str, int] = {}
    items = await docs_llm.translate_quotes(
        llm, body.quotes, lang=body.lang, doc_type=body.doc_type, allow_llm=allow, usage=usage
    )
    if usage:
        await budget.record(db, usage.get("in", 0), usage.get("out", 0))
    n = Counter(x.reason for x in items)
    keep_event = True
    if not needs_llm:
        try:
            ratelimit.check("tr_sample_ev", who.key, _SAMPLE_TR_EVENTS_PER_HOUR, 3600)
        except ratelimit.RateLimited:
            keep_event = False  # 번역은 그대로 주고 계측만 조용히 건너뛴다
    if keep_event:
        await event_service.record(
            db,
            who,
            "doc_translated",
            {
                "lang": body.lang,
                "n": len(items),
                "ok": n["ok"],
                "sample": sum(1 for x in items if x.by == "sample"),
                "mismatch": n["mismatch"],
                "failed": n["failed"],
                "off": n["off"],
            },
        )
    await db.commit()
    why = Counter(x.why for x in items if x.why)
    log.info(json.dumps({"event": "doc_translate", "lang": body.lang, "n": len(items), **n, "why": dict(why)}))
    return DocTranslateOut(
        lang=body.lang,
        items=[
            QuoteTrOut(
                ok=x.reason == "ok",
                text=x.text,
                hl=[list(h) for h in x.hl],
                reason=x.reason,  # type: ignore[arg-type]
                by=x.by,  # type: ignore[arg-type]
            )
            for x in items
        ],
    )
