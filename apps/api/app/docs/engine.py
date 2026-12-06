"""문서 분석 엔진: 정규화 → 유형 판별 → 사실 읽기 → 위험 규칙 → 기한 추출 → 원문 대조 → 서류 용어. LLM 0회.

결과(Analysis)는 화면·저장·LLM 단계가 함께 쓴다. 발췌 위치(start·end)는 Analysis.text(정규화한 원문) 기준이다.
"""

import string
from dataclasses import dataclass, field
from datetime import date

from app.docs import contrast, deadlines, glossary, rules, types
from app.docs import text as T

LANGS = {"ko": "한국어", "en": "English", "zh": "中文", "vi": "Tiếng Việt", "ja": "日本語"}
LEVELS = ("easy", "detail")
DISCLAIMER = (
    "알쓸말은 서류를 쉽게 풀어 주는 정보 서비스예요. 법률·세무·노무 자문이나 대행이 아니며, "
    "규칙과 근거는 전문가 검수 전이에요. "
    "날짜와 금액은 원문과 직접 대조하고, 중요한 결정은 전문가에게 확인하세요."
)
DISCLAIMER_EN = (
    "Alsseulmal explains documents in plain words. It is not legal, tax or labour advice, and its rules are not yet "
    "expert-reviewed. Always compare dates and amounts with the original and ask a professional before "
    "important decisions."
)


def josa_ro(word: str) -> str:
    """'임대차계약서' → '로', '등기부등본' → '으로' (받침이 없거나 ㄹ이면 '로')."""
    for ch in reversed(word):
        if "가" <= ch <= "힣":
            jong = (ord(ch) - 0xAC00) % 28
            return "로" if jong in (0, 8) else "으로"
    return "(으)로"


def conf_label(c: float) -> str:
    return "높음" if c >= 0.75 else "보통" if c >= 0.5 else "낮음"


@dataclass
class Finding:
    code: str
    severity: str
    title: str
    explain: str
    action: str
    basis: str
    confidence: float
    origin: str = "rule"  # rule | ai
    quote: str = ""
    start: int = -1
    end: int = -1
    clause: str = ""
    hl: list[contrast.Span] = field(default_factory=list)
    more: int = 0
    expert: bool = False
    ai_note: str = ""  # LLM이 덧붙인 '이 문서에서는' 한마디 (원문 대조를 통과한 것만)


@dataclass
class Deadline:
    code: str
    title: str
    due: date
    place: str
    note: str
    basis: str
    provenance: str
    expert: bool
    confidence: float
    quote: str = ""
    start: int = -1
    end: int = -1
    hl: list[contrast.Span] = field(default_factory=list)
    anchor: dict | None = None


@dataclass
class FactOut:
    key: str
    label: str
    value: str
    start: int = -1
    end: int = -1


@dataclass
class TermOut:
    """서류에 나온 사전 용어 한 개 ('용어' 탭, ADR-016). 발췌는 이 말이 처음 나온 문장이다."""

    code: str
    term: str  # 표제어 — 서류에 적힌 한국어 그대로
    name: str  # 보여 줄 이름 (설명 언어)
    domain: str
    explain: str
    check: str
    basis: str
    count: int  # 서류에 나온 횟수
    quote: str = ""
    start: int = -1
    end: int = -1
    clause: str = ""
    hl: list[contrast.Span] = field(default_factory=list)
    spans: list[tuple[int, int]] = field(default_factory=list)  # 서류 전체에서 이 말이 나온 자리 (원문에서 보기)


@dataclass
class Analysis:
    text: str
    doc_type: str
    type_confidence: float
    candidates: list[tuple[str, float]]
    facts: list[FactOut]
    findings: list[Finding]
    deadlines: list[Deadline]
    checklist: list[str]
    summary: str
    warnings: list[str]
    lang: str
    level: str
    terms: list[TermOut] = field(default_factory=list)


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _fill(tpl: str, params: dict[str, str]) -> str:
    return string.Formatter().vformat(tpl, (), _Safe(params))


def render_rule(rule: rules.Rule, params: dict[str, str], lang: str, level: str) -> tuple[str, str, str]:
    """규칙의 제목·설명·확인할 것 — 한국어는 수준별, 그 밖의 언어는 영어 문안(LLM이 뒤에서 옮긴다)."""
    if lang == "ko":
        explain = rule.easy if level == "easy" else f"{rule.easy} {rule.detail}"
        return _fill(rule.title, params), _fill(explain, params), _fill(rule.action, params)
    return _fill(rule.en[0], params), _fill(rule.en[1], params), _fill(rule.en[2], params)


_SHORT = {
    "lease": "계약서",
    "registry": "등기부",
    "tax_notice": "고지서",
    "official_letter": "공문",
    "labor_contract": "계약서",
    "grant_notice": "공고",
    "bill": "고지서",
}


def clause_name(clause: str, doc_type: str) -> str:
    """조항 이름을 혼자 읽어도 알 수 있게: '3번' → '공문 3번' ('특약 ③'·'제2조'·'을구 1번'은 그대로)."""
    if clause and clause[0].isdigit():
        return f"{_SHORT.get(doc_type, '문서')} {clause}"
    return clause


def _basis(rule_basis: str, clause: str, quoted: bool) -> str:
    """근거 = 원문 조항(있으면) + 법령·관행."""
    parts = [f"{clause} (원문)" if clause else ("원문" if quoted else ""), rule_basis]
    return " · ".join(p for p in parts if p)


def analyze(
    raw: str,
    *,
    today: date,
    doc_type: str | None = None,
    lang: str = "ko",
    level: str = "easy",
) -> Analysis:
    text = T.normalize(raw)
    guess = types.classify(text)
    code = doc_type if doc_type in types.BY_CODE else guess.code
    dt = types.get(code)
    ctx = rules.Ctx(text=text, segs=T.segments(text), today=today, doc_type=dt.code)
    deadlines.read_facts(ctx)

    findings: list[Finding] = []
    for rule, hit in rules.run(ctx):
        title, explain, action = render_rule(rule, hit.params, lang, level)
        f = Finding(
            rule.code,
            rule.severity,
            title,
            explain,
            action,
            _basis(rule.basis, clause_name(hit.seg.clause, dt.code) if hit.seg else "", hit.seg is not None),
            rule.confidence,
            more=hit.more,
            expert=rule.expert,
        )
        if hit.seg is not None:
            f.quote, f.start, f.end, f.clause = hit.seg.text, hit.seg.start, hit.seg.end, hit.seg.clause
            f.hl = contrast.highlights(hit.seg.text, today, hit.key)
            if hit.key:
                f.hl = sorted(f.hl + _key_span(hit.key, f.hl))
        findings.append(f)

    out_deadlines: list[Deadline] = []
    for d in deadlines.extract(ctx):
        basis = d.basis
        if d.seg is not None and d.provenance in ("sourced", "computed"):
            # 원문에서 나온 날짜: 근거 = 그 문장이 있는 조항 (조항 이름이 없으면 문서 이름)
            if not basis or basis == d.seg.clause:
                basis = f"{clause_name(d.seg.clause, dt.code) or dt.label} (원문)"
        item = Deadline(
            d.code,
            d.title if lang == "ko" or not d.en else d.en,
            d.due,
            d.place,
            d.note,
            basis,
            d.provenance,
            d.expert,
            d.confidence,
            anchor=d.anchor,
        )
        if d.seg is not None:
            item.quote, item.start, item.end = d.seg.text, d.seg.start, d.seg.end
            item.hl = [(d.mark[0], d.mark[1], "date" if d.provenance == "sourced" else "qty")] if d.mark else []
        out_deadlines.append(item)

    facts = [
        FactOut(f.key, f.label, f.value, f.seg.start if f.seg else -1, f.seg.end if f.seg else -1)
        for f in ctx.facts.values()
        if f.key not in ("term_start",)
    ]
    terms: list[TermOut] = []
    for h in glossary.find(text, ctx.segs, dt.code):
        name, explain, check = glossary.render(h.term, lang, level)
        t = TermOut(
            h.term.code,
            h.term.term,
            name,
            h.term.domain,
            explain,
            check,
            h.term.basis,
            h.count,
            start=h.start,
            end=h.end,
            spans=list(h.spans),
        )
        if h.seg is not None:
            t.quote, t.clause = h.seg.text, clause_name(h.seg.clause, dt.code)
            t.hl = [(a, b, "term") for a, b in h.marks]
        terms.append(t)
    warnings: list[str] = []
    if dt.code == "unknown":
        warnings.append("문서 종류를 알아보지 못했어요. 종류를 직접 고르면 더 정확해져요.")
    elif doc_type is None and guess.confidence < 0.5:
        warnings.append(f"'{dt.label}'{josa_ro(dt.label)} 보이지만 확실하지 않아요. 아니라면 종류를 직접 골라 주세요.")
    if len(text) < 200:
        warnings.append("글이 짧아요. 서류의 일부만 들어왔다면 나머지도 넣어 주세요 — 빠진 쪽의 내용은 알 수 없어요.")
    high = sum(1 for f in findings if f.severity == "high")
    risky = sum(1 for f in findings if f.severity != "info")
    if lang == "ko":
        summary = (
            f"{dt.label}{josa_ro(dt.label)} 보여요. "
            f"확인할 곳 {risky}곳(위험 높음 {high}곳), 기한 {len(out_deadlines)}건을 찾았어요."
        )
    else:
        summary = (
            f"This looks like a {dt.en.lower()}. Found {risky} point(s) to check ({high} high) "
            f"and {len(out_deadlines)} deadline(s)."
        )
    return Analysis(
        text=text,
        doc_type=dt.code,
        type_confidence=1.0 if doc_type in types.BY_CODE else guess.confidence,
        candidates=list(guess.candidates),
        facts=facts,
        findings=findings,
        deadlines=out_deadlines,
        checklist=list(dt.checklist),
        summary=summary,
        warnings=warnings,
        lang=lang,
        level=level,
        terms=terms,
    )


def _key_span(key: tuple[int, int], taken: list[contrast.Span]) -> list[contrast.Span]:
    """규칙이 걸린 자리 중 다른 강조와 겹치지 않는 조각만 'key'로 남긴다."""
    out: list[contrast.Span] = []
    cur = key[0]
    for s, e, _ in sorted(taken):
        if e <= cur or s >= key[1]:
            continue
        if s > cur:
            out.append((cur, s, "key"))
        cur = max(cur, e)
    if cur < key[1]:
        out.append((cur, key[1], "key"))
    return out
