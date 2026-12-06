"""원문 다루기: 정규화(글자 수 보존), 문장 나누기, 조항 이름, 날짜·금액 읽기, 개인정보 가리기."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_FULLWIDTH: dict[int, int | None] = {i: i - 0xFEE0 for i in range(0xFF01, 0xFF5F)}
_FULLWIDTH.update({0x3000: 0x20, 0x00A0: 0x20, 0x2002: 0x20, 0x2003: 0x20, 0x2009: 0x20, 0x200B: None, 0xFEFF: None})
_FULLWIDTH.update(
    {ord("～"): ord("~"), ord("〜"): ord("~"), ord("∼"): ord("~"), ord("﹣"): ord("-"), ord("－"): ord("-")}
)
_FULLWIDTH.update({ord("“"): ord('"'), ord("”"): ord('"'), ord("‘"): ord("'"), ord("’"): ord("'")})

# 새 항목이 시작되는 줄 — 이런 줄은 앞줄에 이어 붙이지 않는다
_MARKER = re.compile(
    rf"^\s*(?:제\s*\d+\s*조|[{CIRCLED}]|\d{{1,2}}\s*[.)](?!\d)|\(\d{{1,2}}\)|[가-하]\s*[.)]|[-•·※*○●□■▶▷◆◇]|\[|【|<)"
)
_KEYVAL = re.compile(r"^\s*[가-힣A-Za-z ·/()]{2,14}\s*[:：]")
_MID = re.compile(r"[가-힣,]\s*$")  # 문장이 끝나지 않은 줄
# 이어지는 줄의 시작: 한글·여는 괄호, 또는 날짜·금액처럼 숫자로 시작하는 값
# ('2028. 11. 23.까지' · '12,000,000원은' · '30일 이내').
# PDF·사진에서 읽은 글은 문단 한가운데, 흔히 날짜·금액 바로 앞에서 줄이 끊긴다 — 이어 붙이지 않으면 기한을 놓친다.
# 목록 번호('1.' '2)')는 _MARKER 가, 등기부의 순위번호 줄('3 근저당권설정 …')은 아래 식이 걸러 낸다
# (한두 자리 숫자 뒤에 단위가 없다).
_CONT = re.compile(
    r"^\s*(?:[가-힣(]|\d{3,}|\d{1,3}(?:,\d{3})+|\d{1,2}\s?(?:년|월|일|개월|시|분|원|만|천|억|%|회|명|인|세|㎡))"
)
_LABELNUM = re.compile(r"^\s*[가-힣]{2,8}\s*[:：]?\s+[\d금₩(]")  # '납부기한 2026…' 같은 이름+값 줄
# 날짜 한가운데서 끊긴 줄: '… 2028.' + '11. 23.까지' · '… 2028. 11.' + '23.까지'
# 글자 단위로 줄을 바꾸는 문서(한글 문서로 만든 PDF·그 사진)에서 생긴다. 목록 번호('1. 신청 방법')와 헷갈리지 않게
# 뒷줄이 '월. 일.' 이거나, '일.' 바로 뒤에 조사·괄호가 붙어 있을 때만 잇는다.
_DATE_HEAD_Y = re.compile(r"(?:19|20)\d{2}\s?[.]$")
_DATE_HEAD_YM = re.compile(r"(?:19|20)\d{2}\s?[.]\s?\d{1,2}\s?[.]$")
_DATE_TAIL_MD = re.compile(r"^\d{1,2}\s?[.]\s?\d{1,2}\s?[.]")
_DATE_TAIL_D = re.compile(r"^\d{1,2}[.](?=[가-힣(~-]|$)")


def normalize(raw: str) -> str:
    """글자 모양을 통일하고(전각→반각, 공백 정리) 문단 중간에서 끊긴 줄을 이어 붙인다.

    이어 붙이기는 '\\n' 한 글자를 ' ' 한 글자로 바꾸므로 길이가 같다 — 결과 문자열의 위치가 곧 발췌 위치다."""
    s = unicodedata.normalize("NFC", raw.replace("\r\n", "\n").replace("\r", "\n")).translate(_FULLWIDTH)
    s = s.replace("\t", " ")
    lines = [re.sub(r" {2,}", " ", ln).strip() for ln in s.split("\n")]
    s = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    out = list(s)
    rows = s.split("\n")
    pos = 0
    for i, ln in enumerate(rows[:-1]):
        nxt = rows[i + 1]
        brk = pos + len(ln)  # 이 줄 끝의 '\n' 위치
        pos = brk + 1
        if not ln or not nxt:
            continue
        if (_DATE_HEAD_Y.search(ln) and _DATE_TAIL_MD.match(nxt)) or (
            _DATE_HEAD_YM.search(ln) and _DATE_TAIL_D.match(nxt)
        ):
            out[brk] = " "  # 날짜 한가운데서 끊긴 줄
            continue
        # 문단 중간에서 끊긴 줄만: 앞줄이 한글·쉼표로 끝나고(문장이 안 끝남) 뒷줄이 새 항목·'이름 값' 줄이 아닐 때
        if len(ln) < 18 or not _MID.search(ln) or not _CONT.match(nxt):
            continue
        if _MARKER.match(nxt) or _KEYVAL.match(nxt) or _LABELNUM.match(nxt) or _is_header(nxt):
            continue
        out[brk] = " "
    return "".join(out)


@dataclass(frozen=True)
class Seg:
    """문장(또는 한 줄) 한 토막. start·end 는 정규화한 원문 안의 위치."""

    start: int
    end: int
    text: str
    clause: str  # '특약 ③' · '제2조' · '을구' · '' — 근거 태그에 쓴다
    section: str  # '특약' · '갑구' · '을구' · ''


_SENT_SPLIT = re.compile(r"(?<=[다요음함임됨][.])\s+(?=\S)")
_ARTICLE = re.compile(r"^\s*제\s*(\d+)\s*조")
# 목록 번호: '3.' '3)' '(3)'. 사진에서 읽은 글은 ③ 을 '(3)' 으로, 앞에 따옴표 같은 잡티를 붙여 읽기도 한다
_NUMBERED = re.compile(r"^\s*['\"]?\(?(\d{1,2})\s*[.)](?!\d)")
_TAIL = re.compile(r"이\s*하\s*여\s*백|열람\s*일시|발행\s*일")
_RANK = re.compile(r"^\s*(?:순위번호\s*)?(\d{1,2})(?:-\d+)?\s")  # 등기부 갑구·을구의 순위번호
_SECTION = (
    (re.compile(r"특\s*약"), "특약"),
    (re.compile(r"갑\s*구"), "갑구"),
    (re.compile(r"을\s*구"), "을구"),
    (re.compile(r"표\s*제\s*부"), "표제부"),
)


def _is_header(line: str) -> str | None:
    """'[특약사항]', '【 을 구 】' 같은 구획 제목이면 구획 이름."""
    t = line.strip()
    if len(t) > 40:
        return None
    bracketed = t[:1] in "[【<(" or len(t) <= 14
    for rx, name in _SECTION:
        m = rx.search(t)
        if m and (bracketed or m.start() <= 2):
            return name
    return None


def segments(text: str) -> list[Seg]:
    segs: list[Seg] = []
    section, article, item = "", "", ""
    blank = False
    pos = 0
    for line in text.split("\n"):
        start = pos
        pos += len(line) + 1
        if not line.strip():
            blank = True
            continue
        head = _is_header(line)
        m = _ARTICLE.match(line)
        if blank and not head and not _MARKER.match(line):
            section, article, item = "", "", ""  # 빈 줄 뒤의 새 문단(서명란 등)은 앞 조항에 속하지 않는다
        blank = False
        if head:
            section, article, item = head, "", ""
        if m:
            section, article, item = "", f"제{m.group(1)}조", ""
        if _TAIL.search(line):  # 등기부의 '이하여백'·'열람일시'는 어느 구에도 속하지 않는다
            section, article, item = "", "", ""
        stripped = line.lstrip()
        n = _NUMBERED.match(line)
        rank = _RANK.match(line) if section in ("갑구", "을구") else None
        if stripped[:1] and stripped[0] in CIRCLED:
            item = stripped[0]
        elif rank:
            item = rank.group(1)
        elif n:
            item = n.group(1)
        elif m or head:
            item = ""
        if section == "특약":
            clause = f"특약 {item}" if item else "특약"
        elif section in ("갑구", "을구"):
            clause = f"{section} {item}번" if item else section
        elif article:
            clause = f"{article} {item}" if item and item in CIRCLED else article
        elif item:
            clause = f"{item}번" if item.isdigit() else item
        else:
            clause = section
        cur = 0
        for part in _SENT_SPLIT.split(line):
            idx = line.find(part, cur)
            if idx < 0:  # pragma: no cover - split 결과는 항상 원문 안에 있다
                continue
            cur = idx + len(part)
            lead = len(part) - len(part.lstrip())
            body = part.strip()
            if body:
                s0 = start + idx + lead
                segs.append(Seg(s0, s0 + len(body), body, clause, section))
    return segs


# ---------------------------------------------------------------- 날짜
@dataclass(frozen=True)
class DateHit:
    start: int
    end: int
    day: date
    full: bool  # 연도까지 원문에 있음 (없으면 추정한 연도)


_WD = r"(?:\s*\((?:월|화|수|목|금|토|일)(?:요일)?\))?"
_FULL = re.compile(
    rf"(?<![\d.])((?:19|20)\d{{2}})\s*(?:[.\-/]|년)\s*(\d{{1,2}})\s*(?:[.\-/]|월)\s*(\d{{1,2}})(?!\d)\s*(?:일|\.)?{_WD}"
)
_SHORT_Y = re.compile(rf"(?<![\d.])'?(\d{{2}})\.\s?(\d{{1,2}})\.\s?(\d{{1,2}})\.?(?![\d.]){_WD}")
_MD_KO = re.compile(rf"(?<![\d년])(\d{{1,2}})\s*월\s*(\d{{1,2}})\s*일{_WD}")
_MD_SLASH = re.compile(rf"(?<![\d/.])(\d{{1,2}})/(\d{{1,2}})(?![\d/]){_WD}")
_RANGE_TAIL = re.compile(rf"\s*(?:~|-|부터|–|—)\s*(\d{{1,2}})\s*[.월]\s*(\d{{1,2}})(?!\d)\s*(?:일|\.)?{_WD}")
_DEADLINE_WORD = re.compile(r"까지|기한|마감|납기|이내|만료|종료|신청|접수|제출|납부|신고|지급|회신")


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str, today: date) -> list[DateHit]:
    """원문 안의 날짜. 연도가 없는 '11월 18일'·'11/25'는 가장 가까운 앞의 연도(없으면 올해)로 읽고 full=False."""
    hits: list[DateHit] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= s or a >= e for s, e in taken)

    def add(a: int, b: int, day: date | None, full: bool) -> None:
        if day is not None and free(a, b):
            hits.append(DateHit(a, b, day, full))
            taken.append((a, b))

    for m in _FULL.finditer(text):
        day = _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if day is None:
            continue
        add(m.start(), m.end(), day, True)
        # '2026. 11. 20. ~ 12. 5.' 처럼 뒤쪽 날짜에 연도가 빠진 범위
        t = _RANGE_TAIL.match(text, m.end())
        if t and not _FULL.match(text, t.start(1)):
            mm, dd = int(t.group(1)), int(t.group(2))
            tail = _mk(day.year + (1 if mm < day.month else 0), mm, dd)
            add(t.start(1), t.end(), tail, False)
    for m in _SHORT_Y.finditer(text):
        yy = int(m.group(1))
        if 20 <= yy <= 45:
            add(m.start(), m.end(), _mk(2000 + yy, int(m.group(2)), int(m.group(3))), True)

    def year_for(at: int, mm: int) -> int:
        prev = [h for h in hits if h.full and h.start < at]
        if prev:
            ref = max(prev, key=lambda h: h.start).day
            return ref.year + (1 if mm < ref.month - 6 else 0)
        return today.year + (1 if mm < today.month - 6 else 0)

    for rx in (_MD_KO, _MD_SLASH):
        for m in rx.finditer(text):
            mm, dd = int(m.group(1)), int(m.group(2))
            if rx is _MD_SLASH:
                # '1/2'(분수·비율)과 구분: 같은 문장에 기한 낱말이 있어야 날짜로 본다
                a, b = text.rfind("\n", 0, m.start()) + 1, text.find("\n", m.end())
                if not _DEADLINE_WORD.search(text[a : b if b >= 0 else len(text)]):
                    continue
            add(m.start(), m.end(), _mk(year_for(m.start(), mm), mm, dd), False)
    return sorted(hits, key=lambda h: h.start)


def fmt_date(d: date) -> str:
    return f"{d.month}/{d.day}({'월화수목금토일'[d.weekday()]})"


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y += d.year
    m += 1
    last = [31, 29 if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][
        m - 1
    ]
    return date(y, m, min(d.day, last))


def next_weekday(d: date) -> date:
    """계산한 기한이 토·일이면 다음 월요일 (공휴일은 반영하지 못한다 — 카드에 안내)."""
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


# ---------------------------------------------------------------- 기간·금액
@dataclass(frozen=True)
class Dur:
    start: int
    end: int
    n: int
    unit: str  # day | month | year | week
    days: int


_DUR = re.compile(r"(\d{1,3})\s*(영업일|일|주일|주|개월|달|년)(?:간)?\s*(이내|내에|안에|내|전|후|까지|이상|이하)?")
_UNIT = {
    "일": ("day", 1),
    "영업일": ("day", 1),
    "주": ("week", 7),
    "주일": ("week", 7),
    "개월": ("month", 30),
    "달": ("month", 30),
}
_UNIT["년"] = ("year", 365)


def find_durations(text: str) -> list[Dur]:
    out = []
    for m in _DUR.finditer(text):
        unit, mul = _UNIT[m.group(2)]
        n = int(m.group(1))
        out.append(Dur(m.start(), m.end(), n, unit, n * mul))
    return out


@dataclass(frozen=True)
class Amount:
    start: int
    end: int
    value: int


_NUM_KO = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
_SMALL = {"십": 10, "백": 100, "천": 1000}
_AMT_DIGIT = re.compile(r"(?:금\s*|₩\s*)?(\d{1,3}(?:,\d{3})+|\d{4,})\s*원")
_AMT_MIX = re.compile(
    r"(?:금\s*)?((?:\d[\d,]*\s*억\s*)?(?:\d[\d,]*\s*천\s*)?(?:\d[\d,]*\s*백\s*)?(?:\d[\d,]*\s*)?만|\d[\d,]*\s*억)\s*원"
)
_AMT_HANGUL = re.compile(r"금\s*([일이삼사오육칠팔구십백천만억]{2,})\s*원")


def _mix_value(s: str) -> int:
    s = re.sub(r"[,\s]", "", s)  # 쉼표·공백·줄바꿈(사진에서 읽은 글은 '2천' 과 '만원' 사이에서 줄이 끊기기도 한다)
    total = 0
    if "억" in s:
        a, s = s.split("억", 1)
        total += int(a or 1) * 100_000_000
    if s.endswith("만"):
        s = s[:-1]
        man = 0
        for unit, mul in (("천", 1000), ("백", 100)):
            if unit in s:
                a, s = s.split(unit, 1)
                man += int(a or 1) * mul
        man += int(s) if s else 0
        total += man * 10_000
    return total


def _hangul_value(s: str) -> int:
    total = section = num = 0
    for ch in s:
        if ch in _NUM_KO:
            num = _NUM_KO[ch]
        elif ch in _SMALL:
            section += (num or 1) * _SMALL[ch]
            num = 0
        elif ch == "만":
            total += (section + num or 1) * 10_000
            section = num = 0
        elif ch == "억":
            total += (section + num or 1) * 100_000_000
            section = num = 0
    return total + section + num


def find_amounts(text: str) -> list[Amount]:
    out: list[Amount] = []
    taken: list[tuple[int, int]] = []

    def add(m: re.Match[str], v: int) -> None:
        if v > 0 and all(m.end() <= s or m.start() >= e for s, e in taken):
            out.append(Amount(m.start(), m.end(), v))
            taken.append((m.start(), m.end()))

    for m in _AMT_MIX.finditer(text):
        add(m, _mix_value(m.group(1)))
    for m in _AMT_DIGIT.finditer(text):
        add(m, int(m.group(1).replace(",", "")))
    for m in _AMT_HANGUL.finditer(text):
        add(m, _hangul_value(m.group(1)))
    return sorted(out, key=lambda a: a.start)


def fmt_krw(v: int) -> str:
    if v >= 100_000_000:
        eok, rest = divmod(v, 100_000_000)
        man = rest // 10_000
        return f"{eok}억 {man:,}만원" if man else f"{eok}억원"
    if v >= 10_000 and v % 10_000 == 0:
        return f"{v // 10_000:,}만원"
    return f"{v:,}원"


# ---------------------------------------------------------------- 개인정보 가리기 (길이 보존)
_RRN = re.compile(r"(?<!\d)(\d{6})(\s?-\s?)([1-4])(\d{6})(?!\d)")
_PHONE = re.compile(r"(?<![\d-])(0\d{1,2})([-.\s]?)(\d{3,4})([-.\s]?)(\d{4})(?![\d-])")
_BIZNO = re.compile(r"(?<![\d-])(\d{3})-(\d{2})-(\d{5})(?![\d-])")
_ACCT = re.compile(r"(?<![\d-])\d{2,6}(?:-\d{2,8}){1,3}(?![\d-])")
_ACCT_NEAR = re.compile(r"계좌|은행|금고|예금주|입금|납부번호")
_LONGNUM = re.compile(r"(?<![\d-])\d{12,}(?![\d-])")


def mask_pii(text: str) -> str:
    """주민등록번호·전화·사업자번호·계좌(납부번호)를 같은 길이의 * 로 가린다 — LLM에 보내기 전, 저장·기록 전에 쓴다."""

    def stars(s: str, keep: int = 0) -> str:
        seen = 0
        buf = []
        for ch in s:
            if ch.isdigit():
                seen += 1
                buf.append(ch if seen <= keep else "*")
            else:
                buf.append(ch)
        return "".join(buf)

    text = _RRN.sub(lambda m: m.group(1) + m.group(2) + m.group(3) + "*" * 6, text)
    text = _BIZNO.sub(lambda m: f"{m.group(1)}-{m.group(2)}-*****", text)

    def acct(m: re.Match[str]) -> str:
        s = m.group(0)
        if _FULL.fullmatch(s) or s.count("-") == 0:
            return s
        near = text[max(0, m.start() - 24) : m.start()]
        digits = sum(c.isdigit() for c in s)
        return stars(s, keep=3) if (_ACCT_NEAR.search(near) or digits >= 14) and digits >= 9 else s

    text = _ACCT.sub(acct, text)
    text = _PHONE.sub(lambda m: m.group(1) + m.group(2) + "*" * len(m.group(3)) + m.group(4) + m.group(5), text)
    return _LONGNUM.sub(lambda m: stars(m.group(0), keep=3), text)
