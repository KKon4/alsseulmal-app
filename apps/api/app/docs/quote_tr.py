"""발췌 번역의 검증 — 유저테스트 R4 '원문과 번역을 함께' (ADR-019).

번역은 '참고용'이지만, 계약서 문장에서 숫자·날짜·'않는다'가 틀리면 원문 대조가 거꾸로 사람을 속인다.
그래서 LLM이 옮긴 문장도, 미리 만든 예시 서류의 번역(sample_tr)도 아래를 모두 통과해야 화면에 나간다.

 1. 숫자가 같다 (양쪽): 원문의 숫자·금액·날짜가 번역에 모두 있고, 번역의 숫자는 모두 원문에서 왔다(한 자리 수도).
    날짜는 통째로 맞춘다(2026. 12. 2. = 2026-12-02 = December 2, 2026 = 2026年12月2日),
    금액은 값으로(1억 2천만원 = 120,000,000), 시각은 오전·오후를 풀어(오후 3시 = 3 p.m. = 15:00).
    숫자 낱말은 contrast.number_tokens 를 그대로 쓴다.
 2. 부정이 같다: 원문에 부정(않·아니하·없·못하·금지·불가)이 있으면 번역에도 그 언어의 부정 표현이 있어야 한다.
    영어는 거꾸로도 본다 — 번역에 not·never·cannot·prohibit 이 있으면
    원문에도 부정이나 그에 준하는 말(미납·제외·면제…)이 있어야 한다.
    'No. 1234'(등기 번호)·'no later than'(까지)은 부정으로 세지 않는다.
 3. 번역이 됐다: 비어 있지 않고, 한글이 35%를 넘지 않고, 그 언어의 글자가 있고, 길이가 원문의 0.2~6배.

여기서 판단하지 않는 것: 뜻이 미묘하게 다른 번역(낱말 선택).
그래서 화면은 'AI 번역 · 참고용'이라고 적고 원문을 위에 둔다.
"""

import re
from datetime import date

from app.docs import contrast
from app.docs import text as T

Span = tuple[int, int, str]  # (시작, 끝, 종류) — 종류: date | amount | neg (원문 강조와 같은 이름)

# ---------------------------------------------------------------- 영어 날짜·시각을 숫자 꼴로 (숫자 비교 전용)
_MONTH_NO = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
for _name, _no in list(_MONTH_NO.items()):
    _MONTH_NO[_name[:3]] = _no
_MONTH_NO["sept"] = 9
# 'may'(조동사)는 대문자 May 만 달로 본다
_MON = (
    r"((?i:january|february|march|april|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)|May)\.?"
)
_EN_MDY = re.compile(_MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?!\d)(?:,?\s+((?:19|20)\d{2}))?(?!\d)")
_EN_DMY = re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MON + r"(?:,?\s+((?:19|20)\d{2}))?(?!\d)")
_CJK_YMD = re.compile(r"((?:19|20)\d{2})\s?年\s?(\d{1,2})\s?月\s?(\d{1,2})\s?日")
_CJK_MD = re.compile(r"(?<!\d)(\d{1,2})\s?月\s?(\d{1,2})\s?日")
_VI_DMY = re.compile(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})(?:\s+năm\s+((?:19|20)\d{2}))?", re.I)
# 원문처럼 월/일로 읽는다 (일/월로 썼으면 날짜가 달라 버려진다) — 원문에 연도 없는 날짜가 있을 때만.
# 그 밖에는 '2분의 1' → '1/2' 같은 분수이므로 날짜로 읽지 않는다
_SLASH = re.compile(r"(?<![\d/.])(\d{1,2})/(\d{1,2})(?![\d/])")
_MD_SRC = re.compile(r"\d{1,2}\s*/\s*\d{1,2}|\d{1,2}\s*월\s*\d{1,2}\s*일")
_AMPM = re.compile(r"(?<![\d:])(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b\.?", re.I)
_PM_KO = re.compile(r"오후\s*(\d{1,2})\s*시")
_CIRCLED = {chr(0x2460 + i): str(i + 1) for i in range(20)}  # ① … ⑳


def _ymd(y: str | None, m: int, d: int) -> str:
    return f"{y}-{m:02d}-{d:02d}" if y else f"{m}월 {d}일"


def normalize_tr(tr: str, slash: bool = True) -> tuple[str, dict[str, str]]:
    """번역의 날짜(영어 달 이름 · 年月日 · ngày … tháng · 월/일)와 오전/오후 시각을 숫자 꼴로 바꾼다.
    숫자를 비교할 때만 쓴다(화면에는 번역 그대로). 돌려주는 두 번째 값: {24시간 시 → 번역에 적힌 12시간 시}."""
    s = _EN_MDY.sub(lambda m: _ymd(m.group(3), _MONTH_NO[m.group(1).lower()], int(m.group(2))), tr)
    s = _EN_DMY.sub(lambda m: _ymd(m.group(3), _MONTH_NO[m.group(2).lower()], int(m.group(1))), s)
    s = _CJK_YMD.sub(lambda m: _ymd(m.group(1), int(m.group(2)), int(m.group(3))), s)
    s = _CJK_MD.sub(lambda m: _ymd(None, int(m.group(1)), int(m.group(2))), s)
    s = _VI_DMY.sub(lambda m: _ymd(m.group(3), int(m.group(2)), int(m.group(1))), s)
    if slash:
        s = _SLASH.sub(lambda m: _ymd(None, int(m.group(1)), int(m.group(2))), s)
    times: dict[str, str] = {}

    def hm(m: re.Match[str]) -> str:
        h12 = int(m.group(1))
        h = h12 % 12 + (12 if m.group(3).lower() == "p" else 0)
        times[str(h)] = str(h12)
        return f"{h:02d}:{m.group(2) or '00'}"

    return _AMPM.sub(hm, s), times


def _date_keys(s: str) -> tuple[set[date], set[tuple[int, int]]]:
    """글 속의 날짜 — 연도까지 적힌 것과 (월, 일)만 적힌 것."""
    full: set[date] = set()
    md: set[tuple[int, int]] = set()
    for h in T.find_dates(s, date(2000, 1, 1)):
        if h.full:
            full.add(h.day)
        else:
            md.add((h.day.month, h.day.day))
    return full, md


def _dates_differ(src: str, norm: str) -> bool:
    """날짜를 통째로 맞춘다 (숫자 조각만 맞추면 같은 날짜가 두 번 나오는 문장에서 하나를 바꿔도 지나간다).
    연도 없는 원문 날짜(범위의 뒤쪽 '~ 12. 5.' 포함)는 번역이 연도를 붙여도 월·일이 같으면 같다고 본다 —
    원문 어디에도 없는 연도를 붙였으면 숫자 검사가 따로 잡는다."""
    sf, smd = _date_keys(src)
    tf, tmd = _date_keys(norm)
    t_md_all = tmd | {(d.month, d.day) for d in tf}
    s_md_all = smd | {(d.month, d.day) for d in sf}
    return (
        any(d not in tf for d in sf)
        or any(x not in t_md_all for x in smd)
        or any(d not in sf and (d.month, d.day) not in smd for d in tf)
        or any(x not in s_md_all for x in tmd)
    )


# ---------------------------------------------------------------- 부정
# 원문(한국어)의 부정 — 이것이 있으면 번역에도 부정이 있어야 한다.
# 낱말 안에 우연히 든 것은 빼다: 임금지급·자금지원(금지) · 잘못한(못한) · 불가피(불가)
KO_NEG = re.compile(r"않|아니하|아니한|아니면|아닌|없|(?<!잘)못하|(?<!잘)못한|금지(?![급원출불정])|불가(?!피)")
# 번역에 강한 부정이 있을 때 원문에 있어야 하는 말 (부정 + 그에 준하는 말: 미납·제외·면제·생략 …)
_KO_NEG_WIDE = re.compile(
    KO_NEG.pattern
    + r"|미납|미제출|미지급|미신고|미이행|미가입|미등록|제외|면제|포기|불문|불이행|불허|무효|비과세|생략|외에는"
)
_NO = r"\bno\b(?!\.?\s*\d)(?!\s+(?:later|more|less|fewer|earlier|sooner)\s+than)"
NEG_CUES: dict[str, re.Pattern[str]] = {
    "en": re.compile(
        r"\bnot\b|n['’]t\b|\bnever\b|\bnone\b|\bnothing\b|\bnor\b|\bneither\b|\bwithout\b|\bcannot\b|\bunless\b"
        r"|\bunable\b|\bimpossibl\w*|\bprohibit\w*|\bforbid\w*|\bban(?:s|ned|ning)?\b|\bfail(?:s|ed|ing|ure)?\b"
        r"|\brefus\w*|" + _NO,
        re.I,
    ),
    "zh": re.compile(r"不|没|沒|无|無|未|禁|勿|非|免|否|拒"),
    "ja": re.compile(r"ない|なく|なし|ません|せず|ず[、。にもとは]|禁止|不|無|未|非|免|拒"),
    "vi": re.compile(r"\bkhông\b|\bchưa\b|\bcấm\b|\bchẳng\b|\bđừng\b|\bmiễn\b|\btừ chối\b", re.I),
}
# 거꾸로 보는 강한 부정 (영어만 — 다른 언어는 '不動産'처럼 부정 글자가 낱말 안에 흔해 거꾸로 보면 맞는 번역을 버린다)
_EN_STRONG = re.compile(r"\bnot\b|n['’]t\b|\bnever\b|\bcannot\b|\bprohibit\w*|\bforbid\w*", re.I)

# ---------------------------------------------------------------- 글자
_HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")
_SCRIPT = {
    "en": re.compile(r"[A-Za-z]"),
    "vi": re.compile(r"[A-Za-zÀ-ỹ]"),
    "zh": re.compile(r"[一-鿿]"),
    "ja": re.compile(r"[぀-ヿ一-鿿]"),
}
_LEAD = re.compile(r"^\s*(?:\[\d+\]|translation\s*:)\s*", re.I)


def clean(tr: object, limit: int = 3000) -> str:
    """LLM이 붙이기 쉬운 군더더기(우리가 붙인 줄 번호 [n] · 감싼 따옴표 · 'Translation:')를 걷고 공백을 한 칸으로."""
    s = re.sub(r"\s+", " ", str(tr or "")).strip()
    s = _LEAD.sub("", s).strip()
    if len(s) >= 2 and s[0] in "\"“'‘" and s[-1] in "\"”'’":
        s = s[1:-1].strip()
    return s[:limit]


def _hangul_share(s: str) -> float:
    letters = [c for c in s if c.isalpha()]
    return sum(1 for c in letters if _HANGUL.match(c)) / len(letters) if letters else 0.0


def _has(tok: str, pool: set[str]) -> bool:
    """금액은 값으로 맞춘다 — 'amt:120000000' 은 '120,000,000'(원 없이 쓴 번역)과 같다."""
    if tok in pool:
        return True
    if tok.startswith("amt:"):
        return tok[4:] in pool
    return f"amt:{tok}" in pool


def check(src: str, tr: str, lang: str) -> str | None:
    """번역이 원문과 맞으면 None, 아니면 버리는 까닭 (empty · untranslated · length · dates · numbers_missing ·
    numbers_foreign · negation_dropped · negation_added). src 는 LLM이 본 글(가린 원문)이어야 한다."""
    if not tr.strip():
        return "empty"
    has_ko = bool(_HANGUL.search(src))
    if has_ko:
        script = _SCRIPT.get(lang)
        if _hangul_share(tr) > 0.35 or (script is not None and not script.search(tr)):
            return "untranslated"
        if not (0.2 * len(src) <= len(tr) <= 6 * len(src) + 40):
            return "length"
    norm, times = normalize_tr(tr, slash=bool(_MD_SRC.search(src)))
    if _dates_differ(src, norm):
        return "dates"
    # 숫자 — '0'(000-00-00000 같은 가린·가상 번호)은 세지 않는다
    pm = {m.group(1): str(int(m.group(1)) + 12) for m in _PM_KO.finditer(src) if 1 <= int(m.group(1)) <= 11}
    have = (contrast.number_tokens(norm, loose=True) | set(times.values())) - {"0"}
    for tok in contrast.number_tokens(src) - {"0"}:
        if _has(tok, have) or (tok in pm and pm[tok] in have):  # 오후 3시 = 15:00
            continue
        return "numbers_missing"
    allowed = contrast.number_tokens(src, loose=True) | set(pm.values()) | {_CIRCLED[c] for c in src if c in _CIRCLED}
    for tok in contrast.number_tokens(norm, loose=True) - {"0"}:
        if _has(tok, allowed) or (tok in times and times[tok] in allowed):  # 3시 = 3 p.m.
            continue
        return "numbers_foreign"
    cue = NEG_CUES.get(lang)
    if cue is not None and KO_NEG.search(src) and not cue.search(tr):
        return "negation_dropped"
    if lang == "en" and _EN_STRONG.search(tr) and not _KO_NEG_WIDE.search(src):
        return "negation_added"
    return None


# ---------------------------------------------------------------- 번역 안의 강조 (원문 강조와 같은 색으로 맞춰 보게)
_TR_DATES = (
    re.compile(r"(?<![\d.])(?:19|20)\d{2}-\d{2}-\d{2}(?!\d)"),
    _EN_MDY,
    _EN_DMY,
    re.compile(r"(?:(?:19|20)\d{2}\s?年\s?)?\d{1,2}\s?月\s?\d{1,2}\s?日"),
    re.compile(r"ngày\s+\d{1,2}\s+tháng\s+\d{1,2}(?:\s+năm\s+(?:19|20)\d{2})?", re.I),
)
_TR_NUM = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d{4,})(?![\d,])")
_CUR_BEFORE = re.compile(r"(?:KRW|₩)\s?$")
_CUR_AFTER = re.compile(r"\s?(?:KRW|won|원|韩元|韓元|ウォン|đồng)", re.I)


def highlights(src: str, tr: str, lang: str) -> list[Span]:
    """번역 안의 날짜·금액(원문과 같은 값)·부정 표현의 자리. 겹치면 날짜 > 금액 > 부정."""
    cand: list[tuple[int, int, str, int]] = []
    for rx in _TR_DATES:
        cand += [(m.start(), m.end(), "date", 0) for m in rx.finditer(tr)]
    values = {a.value for a in T.find_amounts(src)}
    if values:
        for m in _TR_NUM.finditer(tr):
            if int(m.group(0).replace(",", "")) not in values:
                continue
            a, b = m.start(), m.end()
            pre = _CUR_BEFORE.search(tr[max(0, a - 4) : a])
            if pre:
                a -= len(pre.group(0))
            post = _CUR_AFTER.match(tr, b)
            if post:
                b = post.end()
            cand.append((a, b, "amount", 1))
    cue = NEG_CUES.get(lang)
    if cue is not None and KO_NEG.search(src):
        cand += [(m.start(), m.end(), "neg", 2) for m in cue.finditer(tr)]
    out: list[Span] = []
    for s, e, k, _ in sorted(cand, key=lambda x: (x[3], x[0])):
        if all(e <= a or s >= b for a, b, _k in out):
            out.append((s, e, k))
    return sorted(out)
