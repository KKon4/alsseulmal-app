"""원문 대조 (BMC 공유 엔진 '원문 대조'): 쉬운 설명에서 사라지기 쉬운 결정적 디테일을 원문 그대로 짚는다.

- highlights(): 발췌 안의 날짜·금액·수량어(이상·이하·미만·까지…)·접속어(및·또는·다만…)·부정/의무 표현·나열 쉼표의 위치
- foreign_numbers(): 설명문에 원문(과 규칙 설명)에 없는 숫자·금액이 섞였는지 — LLM 설명을 받아들일지 정하는 검사
"""

import re
from datetime import date

from app.docs import text as T

Span = tuple[int, int, str]  # (시작, 끝, 종류) — 종류: date | amount | qty | conj | neg | comma | key

_QTY = re.compile(
    r"이상|이하|초과|미만|이내|(?<=[\d일월년시])\s?이전|(?<=[\d일월년시])\s?이후|까지|부터|최대|최소|각각|전부|일부|모두|모든|일체|전액"
    r"|매월|매년|마다|한하여|에 한해|한정"
)
_CONJ = re.compile(r"및|또는|혹은|다만|단,|하거나|이거나|제외(?!\s?대상)|포함|불문하고|관계없이|외에는")
_NEG = re.compile(
    r"아니한다|아니하면|아니하고|아니하거나|않는다|않으면|않기로|않고|없다|없으며|할 수 없|못한다|금지"
    r"|하여야 한다|해야 한다"
    r"|할 수 있다|책임을 지지|면제|포기|불가"
)
_PRIORITY = {"date": 0, "amount": 1, "key": 2, "neg": 3, "qty": 4, "conj": 5, "comma": 6}


def highlights(quote: str, today: date, key: tuple[int, int] | None = None) -> list[Span]:
    cand: list[Span] = [(h.start, h.end, "date") for h in T.find_dates(quote, today)]
    cand += [(a.start, a.end, "amount") for a in T.find_amounts(quote)]
    if key and 0 <= key[0] < key[1] <= len(quote):
        cand.append((key[0], key[1], "key"))
    for rx, kind in ((_NEG, "neg"), (_QTY, "qty"), (_CONJ, "conj")):
        cand += [(m.start(), m.end(), kind) for m in rx.finditer(quote)]
    if _CONJ.search(quote):  # 나열에서는 쉼표 하나가 범위를 바꾼다
        cand += [(m.start(), m.end(), "comma") for m in re.finditer(",", quote)]
    out: list[Span] = []
    for s, e, k in sorted(cand, key=lambda x: (_PRIORITY[x[2]], x[0])):
        if k == "key":  # 규칙이 걸린 자리는 다른 강조를 덮지 않고 바탕으로만 둔다
            continue
        if all(e <= a or s >= b for a, b, _ in out):
            out.append((s, e, k))
    return sorted(out)


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_UNIT_AFTER = re.compile(r"\s*(?:%|퍼센트|일|월|년|원|회|기|인|명|배|개|주|시|분|조|항|호|번|건|세|차)")


def number_tokens(s: str, loose: bool = False) -> set[str]:
    """글 속의 숫자 낱말. 금액은 값으로 묶어('amt:120000000') '1억 2천만원'과 '120,000,000원'을 같게 보고,
    날짜는 연·월·일로 풀어 '2026. 12. 2.'와 '12월 2일'을 같게 본다. loose=True(원문 쪽)면 한 자리 수도 모두 센다."""
    toks: set[str] = set()
    masked = list(s)

    def blank(a: int, b: int) -> None:
        for i in range(a, b):
            masked[i] = " "

    for h in T.find_dates(s, date(2000, 1, 1)):
        toks |= {str(h.day.month), str(h.day.day)} | ({str(h.day.year)} if h.full else set())
        blank(h.start, h.end)
    for a in T.find_amounts("".join(masked)):
        toks.add(f"amt:{a.value}")
        blank(a.start, a.end)
    rest = "".join(masked)
    for m in _NUM.finditer(rest):
        tok = m.group(0).replace(",", "").lstrip("0") or "0"
        if not loose and len(tok) == 1 and not _UNIT_AFTER.match(rest, m.end()):
            continue  # '1)' 같은 목록 번호는 내용이 아니다
        toks.add(tok)
    return toks


def foreign_numbers(candidate: str, sources: list[str]) -> set[str]:
    """candidate 에만 있고 sources 어디에도 없는 숫자·금액. 비어 있어야 '원문에 없는 수치를 지어내지 않았다'."""
    allowed: set[str] = set()
    for src in sources:
        allowed |= number_tokens(src, loose=True)
    plain = {t for t in allowed if not t.startswith("amt:")}
    out = set()
    for tok in number_tokens(candidate):
        if tok in allowed:
            continue
        if tok.startswith("amt:") and tok[4:] in plain:
            continue
        if f"amt:{tok}" in allowed:  # 'KRW 8,400,000' 처럼 '원' 없이 쓴 금액
            continue
        out.add(tok)
    return out
