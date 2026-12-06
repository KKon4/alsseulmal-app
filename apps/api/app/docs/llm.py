"""LLM 단계 — 쉬운 설명·다국어·추가 발견·질문 답변·발췌 번역(ADR-019). app/ai/llm.py 를 통해서만 부른다.

'원문에 없는 것은 말하지 않는다'를 코드로 지킨다 (ADR-010 '지어내기 금지'의 문서판):
 - 인용(quote)은 정규화한 원문의 부분 문자열이어야 한다. 아니면 그 항목을 버린다.
 - 설명문에 원문·규칙 설명 어디에도 없는 숫자·금액이 있으면 그 설명을 버리고 규칙 문안을 그대로 쓴다.
 - LLM이 찾은 기한은 인용 안에서 우리 파서가 같은 날짜를 읽어 낼 때만 받는다.
 - LLM만 찾은 항목은 확신도 상한(AI_FINDING_CONF)이 있고 화면에 'AI 추가 발견'으로 표시된다.
LLM에 보내는 원문은 주민번호·전화·계좌를 가린 것이다 (길이 보존이라 발췌 위치가 그대로 맞는다).
"""

import re
from dataclasses import dataclass, field
from datetime import date

from app.ai.llm import LLM, LLMError
from app.ai.prompts import render
from app.docs import contrast, engine, quote_tr, rules, sample_tr, types
from app.docs import text as T
from app.settings import get_settings

AI_FINDING_CONF = 0.55  # LLM만 찾은 위험 신호의 확신도 상한 ('보통' 아래쪽)
_TASK_KO = (
    "[이미 찾은 위험 신호]의 각 code 에 대해, 그 문장이 **이 문서에서** 구체적으로 무엇을 뜻하는지 explain 에 "
    "[수준]에 맞게 1~2문장으로 씁니다(원문의 숫자·날짜 그대로). title·action 은 빈 문자열로 둡니다."
)
_TASK_OTHER = (
    "[이미 찾은 위험 신호]의 각 code 에 대해 title·explain·action 을 [설명 언어]·[수준]으로 옮겨 씁니다. "
    "뜻을 바꾸지 말고 숫자는 그대로."
)
_CARDS_KO = "빈 배열 [] 로 둡니다."
_CARDS_OTHER = (
    "[이미 찾은 기한]의 각 code 에 대해 제목·처리 장소·메모를 [설명 언어]로 옮겨 씁니다. 날짜와 숫자는 바꾸지 않고, "
    "기관·사이트 이름(주민센터, 정부24, 홈택스 등)은 원래 이름을 괄호 안에 남깁니다."
)
AI_DEADLINE_CONF = 0.7  # LLM이 찾고 우리 파서가 날짜를 확인한 기한


@dataclass
class ReviewNote:
    used: bool = False
    explained: int = 0  # 받아들인 설명 수
    rejected: int = 0  # 인용·숫자 검증에서 버린 항목 수
    extra: int = 0
    deadlines: int = 0
    reasons: list[str] = field(default_factory=list)


def numbered(text: str, limit: int) -> str:
    """문장마다 [n] 을 붙인 원문(가린 것). 너무 길면 앞에서부터 limit 자."""
    masked = T.mask_pii(text)
    lines = []
    size = 0
    for i, seg in enumerate(T.segments(masked), 1):
        line = f"[{i}] {seg.text}"
        size += len(line) + 1
        if size > limit:
            lines.append("(이하 생략 — 문서가 길어 뒷부분은 보내지 않았습니다)")
            break
        lines.append(line)
    return "\n".join(lines)


_WS = re.compile(r"\s+")
_LINE_NO = re.compile(r"^\s*\[\d+\]\s*")


def locate(quote: str, text: str) -> tuple[int, int] | None:
    """인용이 원문에 글자 그대로 있는지. 공백 차이(줄바꿈·여러 칸)만 봐준다. 있으면 원문 안의 (시작, 끝)."""
    q = _LINE_NO.sub("", quote or "").strip().strip('"“”')
    if len(q) < 6:
        return None
    i = text.find(q)
    if i >= 0:
        return i, i + len(q)
    parts = [re.escape(p) for p in _WS.split(q) if p]
    m = re.search(r"\s+".join(parts), text) if parts else None
    return (m.start(), m.end()) if m else None


def _seg_at(segs: list[T.Seg], start: int, end: int) -> T.Seg | None:
    for s in segs:
        if s.start <= start and end <= s.end + 1:
            return s
    return None


def _clean(v: object, limit: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


async def review(
    llm: LLM, a: engine.Analysis, *, today: date, usage: dict[str, int] | None = None
) -> tuple[engine.Analysis, ReviewNote]:
    """규칙 결과(a)에 LLM의 요약·설명·추가 발견을 합친다. 실패하면 a 그대로 (note.used=False)."""
    s = get_settings()
    note = ReviewNote()
    if not llm.enabled:
        note.reasons.append("llm_off")
        return a, note
    masked = T.mask_pii(a.text)
    korean = a.lang == "ko"
    prompt = render(
        "doc_review",
        explain_task=_TASK_KO if korean else _TASK_OTHER,
        cards_task=_CARDS_KO if korean else _CARDS_OTHER,
        doc_type=types.get(a.doc_type).label,
        lang=engine.LANGS.get(a.lang, a.lang),
        level=a.level,
        today=today.isoformat(),
        findings="\n".join(
            f"- code={f.code} | {f.title} | 원문: {T.mask_pii(f.quote) or '(문서에 없음)'}" for f in a.findings
        )
        or "(없음)",
        deadlines="\n".join(
            f"- {d.code} | {d.title} | {d.due.isoformat()} | {d.place or '-'} | {d.note or '-'}" for d in a.deadlines
        )
        or "(없음)",
        document=numbered(a.text, s.DOC_LLM_MAX_CHARS),
    )
    try:
        out = await llm.complete_json(
            prompt,
            name="doc_review",
            timeout=s.DOC_LLM_TIMEOUT_S,
            temperature=0.2,
            max_tokens=s.DOC_LLM_MAX_TOKENS,
            usage=usage,
        )
    except LLMError as e:
        note.reasons.append(type(e).__name__)
        return a, note
    note.used = True
    segs = T.segments(a.text)

    # A. 요약 — 원문에 없는 숫자가 섞이면 규칙 요약을 그대로 둔다
    summary = _clean(out.get("summary"), 400)
    if summary and not contrast.foreign_numbers(summary, [masked, a.summary]):
        a.summary = summary
    elif summary:
        note.rejected += 1
        note.reasons.append("summary_numbers")

    # B. 설명 다시 쓰기 (언어·수준) — 규칙 문안과 원문에 없는 숫자가 있으면 버린다
    by_code = {f.code: f for f in a.findings}
    for item in out.get("explain") or []:
        if not isinstance(item, dict):
            continue
        f = by_code.get(str(item.get("code", "")))
        if f is None or f.origin != "rule":
            continue
        rule = rules.BY_CODE.get(f.code)
        sources = [masked, f.title, f.explain, f.action, f.basis]
        if rule:
            sources += [rule.title, rule.easy, rule.detail, rule.action, *rule.en]
        title, explain, action = (
            _clean(item.get("title"), 120),
            _clean(item.get("explain"), 600),
            _clean(item.get("action"), 240),
        )
        if not explain or contrast.foreign_numbers(" ".join((title, explain, action)), sources):
            note.rejected += 1
            note.reasons.append(f"explain_numbers:{f.code}")
            continue
        if korean:
            f.ai_note = explain  # 규칙 설명은 그대로 두고 '이 문서에서는' 한마디만 덧붙인다
        else:
            f.explain = explain  # 다른 언어: 규칙의 영어 문안을 그 언어로 옮긴 것으로 바꾼다
            if title:
                f.title = title
            if action:
                f.action = action
        note.explained += 1

    # C. 추가 발견 — 인용이 원문에 그대로 있어야 한다
    taken = {(f.start, f.end) for f in a.findings if f.start >= 0}
    for item in (out.get("extra") or [])[:3]:
        if not isinstance(item, dict):
            continue
        span = locate(str(item.get("quote", "")), masked)
        title, why, action = (
            _clean(item.get("title"), 120),
            _clean(item.get("why"), 500),
            _clean(item.get("action"), 240),
        )
        if span is None or not title or not why:
            note.rejected += 1
            note.reasons.append("extra_quote")
            continue
        seg = _seg_at(segs, *span)
        start, end = (seg.start, seg.end) if seg else span
        if (start, end) in taken:
            continue  # 이미 규칙이 짚은 문장
        quote = a.text[start:end]
        if contrast.foreign_numbers(" ".join((title, why, action)), [masked]):
            note.rejected += 1
            note.reasons.append("extra_numbers")
            continue
        taken.add((start, end))
        clause = engine.clause_name(seg.clause, a.doc_type) if seg else ""
        a.findings.append(
            engine.Finding(
                f"ai.{len([f for f in a.findings if f.origin == 'ai']) + 1}",
                "mid" if item.get("severity") == "mid" else "low",
                title,
                why,
                action,
                f"{clause} (원문)" if clause else "원문",
                AI_FINDING_CONF,
                origin="ai",
                quote=quote,
                start=start,
                end=end,
                clause=clause,
                hl=contrast.highlights(quote, today),
            )
        )
        note.extra += 1

    # D. 추가 기한 — 인용 안에서 우리 파서가 같은 날짜를 읽어야 한다 (계산한 날짜는 받지 않는다)
    have = {(d.due, d.start) for d in a.deadlines}
    for item in (out.get("deadlines") or [])[:3]:
        if not isinstance(item, dict):
            continue
        span = locate(str(item.get("quote", "")), masked)
        try:
            day = date.fromisoformat(str(item.get("date", "")))
        except ValueError:
            day = None
        title = _clean(item.get("title"), 80)
        if span is None or day is None or not title:
            note.rejected += 1
            note.reasons.append("deadline_quote")
            continue
        seg = _seg_at(segs, *span)
        start, end = (seg.start, seg.end) if seg else span
        quote = a.text[start:end]
        hits = [h for h in T.find_dates(quote, today) if h.day == day]
        if not hits:
            note.rejected += 1
            note.reasons.append("deadline_date")
            continue
        if any(d == day for d, _ in have) or day < today:
            continue  # 이미 있는 날짜, 지난 날짜(할 일이 아니다)
        clause = engine.clause_name(seg.clause, a.doc_type) if seg else ""
        a.deadlines.append(
            engine.Deadline(
                f"ai.date.{note.deadlines + 1}",
                title,
                day,
                "",
                "AI가 찾은 기한이에요. 날짜는 원문에서 확인했지만 무엇의 기한인지는 원문과 대조하세요.",
                f"{clause or types.get(a.doc_type).label} (원문)",
                "sourced",
                False,
                AI_DEADLINE_CONF if hits[0].full else 0.5,
                quote=quote,
                start=start,
                end=end,
                hl=[(hits[0].start, hits[0].end, "date")],
            )
        )
        have.add((day, start))
        note.deadlines += 1
    # E. 다른 언어: 기한 카드의 제목·장소·메모를 그 언어로 (숫자가 달라지면 버린다)
    if not korean:
        cards = {d.code: d for d in a.deadlines}
        for item in out.get("cards") or []:
            if not isinstance(item, dict):
                continue
            card = cards.get(str(item.get("code", "")))
            if card is None:
                continue
            title, place, memo = (
                _clean(item.get("title"), 120),
                _clean(item.get("place"), 160),
                _clean(item.get("note"), 600),
            )
            if not title or contrast.foreign_numbers(
                " ".join((title, place, memo)), [masked, card.title, card.place, card.note]
            ):
                note.rejected += 1
                note.reasons.append(f"card_numbers:{card.code}")
                continue
            card.title, card.place, card.note = title, place or card.place, memo or card.note
    a.deadlines.sort(key=lambda d: d.due)
    order = rules.SEVERITY_ORDER
    a.findings.sort(key=lambda f: (order.get(f.severity, 9), f.origin != "rule"))
    return a, note


@dataclass
class Answer:
    answer: str
    quotes: list[tuple[int, int, str]]  # (시작, 끝, 원문 발췌)
    grounded: bool  # 근거 인용이 원문에서 확인됨
    unknown: bool  # 문서에 답이 없음
    by: str  # llm | search | none


_STOP = set(
    "은 는 이 가 을 를 에 의 와 과 도 로 으로 에서 한 하는 하나요 인가요 무엇 언제 어떻게 얼마 뭐 왜 수".split()
    + "있나요 되나요 건가요".split()
)


_JOSA = re.compile(r"(인가요|인지|이란|으로|에서|에게|까지|부터|은|는|이|가|을|를|의|에|도|로|와|과|요)$")


def search(question: str, text: str, k: int = 3) -> list[tuple[int, int, str]]:
    """LLM 없이: 질문의 낱말이 많이 겹치는 원문 문장 k개 (실패해도 계속 — 관련 원문이라도 보여 준다)."""
    words = []
    for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", question):
        if w in _STOP:
            continue
        bare = _JOSA.sub("", w)
        words.append(bare if len(bare) >= 2 else w)
    scored = []
    for seg in T.segments(text):
        # 낱말이 통째로 있으면 2점, 앞 두 글자만 같으면 1점
        score = sum(2 if w in seg.text else 1 if w[:2] in seg.text else 0 for w in words)
        if score:
            scored.append((score, seg))
    scored.sort(key=lambda x: (-x[0], x[1].start))
    return [(s.start, s.end, s.text) for _, s in scored[:k]]


async def answer(
    llm: LLM, text: str, question: str, *, doc_type: str, lang: str, level: str, usage: dict[str, int] | None = None
) -> Answer:
    """문서에 근거한 질문 답변. 인용이 원문에서 확인되지 않으면 답을 내지 않고 관련 원문만 돌려준다."""
    s = get_settings()
    related = search(question, text)
    if not llm.enabled:
        return Answer("", related, False, not related, "search" if related else "none")
    masked = T.mask_pii(text)
    prompt = render(
        "doc_qa",
        doc_type=types.get(doc_type).label,
        lang=engine.LANGS.get(lang, lang),
        level=level,
        document=numbered(text, s.DOC_LLM_MAX_CHARS),
        question=T.mask_pii(question)[:300],
    )
    try:
        out = await llm.complete_json(
            prompt,
            name="doc_qa",
            timeout=s.DOC_QA_TIMEOUT_S,
            temperature=0.2,
            max_tokens=s.DOC_QA_MAX_TOKENS,
            usage=usage,
        )
    except LLMError:
        return Answer("", related, False, not related, "search" if related else "none")
    ans = _clean(out.get("answer"), 700)
    if out.get("unknown") is True:
        return Answer(ans, [], False, True, "llm")  # 문서에 답이 없다 — 엉뚱한 발췌를 붙이지 않는다
    spans: list[tuple[int, int, str]] = []
    segs = T.segments(text)
    for q in (out.get("quotes") or [])[:3]:
        span = locate(str(q), masked)
        if span:
            seg = _seg_at(segs, *span)
            a0, b0 = (seg.start, seg.end) if seg else span
            if (a0, b0, text[a0:b0]) not in spans:
                spans.append((a0, b0, text[a0:b0]))
    if not ans or not spans or contrast.foreign_numbers(ans, [masked, question]):
        # 근거를 확인하지 못한 답은 보여 주지 않는다
        return Answer("", related, False, not related, "search" if related else "none")
    return Answer(ans, spans, True, False, "llm")


# ---------------------------------------------------------------- 발췌 번역 (유저테스트 R4, ADR-019)
@dataclass
class QuoteTr:
    text: str | None  # 검증을 통과한 번역 (아니면 None)
    hl: list[tuple[int, int, str]]  # 번역 안의 날짜·금액·부정 자리
    reason: str  # ok | mismatch | off | failed
    by: str  # sample | llm | none
    why: str = ""  # 버린 까닭 (quote_tr.check 의 코드 — 기록에는 이것만 남긴다)


def prepared_tr(quote: str, lang: str) -> QuoteTr | None:
    """예시 서류의 조각이면 미리 둔 영어 번역 (LLM 0회).
    검증을 못 넘으면(예시 서류를 고쳤는데 표를 안 고친 경우) None — LLM 쪽으로 넘어간다."""
    if lang != "en":
        return None
    en = sample_tr.lookup(quote)
    if en is None or quote_tr.check(quote, en, lang) is not None:
        return None
    return QuoteTr(en, quote_tr.highlights(quote, en, lang), "ok", "sample")


async def translate_quotes(
    llm: LLM,
    quotes: list[str],
    *,
    lang: str,
    doc_type: str | None,
    allow_llm: bool,
    usage: dict[str, int] | None = None,
) -> list[QuoteTr]:
    """발췌를 고른 언어로 옮긴다. 미리 둔 번역이든 LLM이든 quote_tr.check(숫자·날짜·부정·글자)를 통과한 것만 낸다.
    LLM에는 가린 발췌(주민번호·전화·계좌)만 보내고, 검증도 그 가린 글과 맞춘다. 실패하면 그 발췌는 원문만 보인다."""
    s = get_settings()
    out: list[QuoteTr | None] = [prepared_tr(q, lang) for q in quotes]
    todo = [i for i, x in enumerate(out) if x is None]
    if todo and not (allow_llm and llm.enabled):
        for i in todo:
            out[i] = QuoteTr(None, [], "off", "none")
        todo = []
    if todo:
        masked = {i: T.mask_pii(quotes[i]) for i in todo}
        prompt = render(
            "doc_quote_tr",
            lang=engine.LANGS.get(lang, lang),
            doc_type=types.get(doc_type).label,
            quotes="\n".join(f"[{k}] {masked[i]}" for k, i in enumerate(todo, 1)),
        )
        try:
            data = await llm.complete_json(
                prompt,
                name="doc_quote_tr",
                timeout=s.DOC_TR_TIMEOUT_S,
                temperature=0.1,
                max_tokens=s.DOC_TR_MAX_TOKENS,
                usage=usage,
            )
        except LLMError as e:
            for i in todo:
                out[i] = QuoteTr(None, [], "failed", "llm", type(e).__name__)
            data = None
        if data is not None:
            got: dict[int, str] = {}
            for item in data.get("items") or []:
                if not isinstance(item, dict):
                    continue
                try:
                    k = int(item.get("i"))  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    continue
                got.setdefault(k, quote_tr.clean(item.get("tr")))
            for k, i in enumerate(todo, 1):
                tr = got.get(k, "")
                if not tr:
                    out[i] = QuoteTr(None, [], "failed", "llm", "missing")
                    continue
                why = quote_tr.check(masked[i], tr, lang)
                out[i] = (
                    QuoteTr(None, [], "mismatch", "llm", why)
                    if why
                    else QuoteTr(tr, quote_tr.highlights(masked[i], tr, lang), "ok", "llm")
                )
    return [x if x is not None else QuoteTr(None, [], "failed", "none", "internal") for x in out]
