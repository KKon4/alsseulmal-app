"""기한 추출 (BMC 핵심 자원 '기한 달력 엔진'): 문서에서 '언제까지 무엇을'을 뽑고, 그 날짜가 어디서 왔는지를 함께 남긴다.

출처 유형(provenance)
  sourced  날짜가 원문에 그대로 적혀 있다              → 발췌 + 날짜 강조, 확신도 높음
  computed 원문에 '○일 이내' 규칙과 기준일이 있어 계산 → 발췌(규칙 강조) + '계산한 날짜 · 확인 필요'
  derived  원문에 없다. 일반 규칙(법령·관행)으로 계산   → 발췌 없음 + '확인 필요', 근거는 '일반 규칙 · 검수 전'
expert=True 는 대응 방법이 전문 영역이라는 표지('전문가 확인 필요'). 확신도 0.5 미만도 같은 표지를 단다.
계산한 날짜가 토·일이면 다음 월요일로 옮긴다. 원문에 적힌 날짜는 옮기지 않는다.
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.docs import text as T
from app.docs.rules import Ctx, Fact

GENERAL = " — 일반 규칙 · 검수 전"


@dataclass
class Draft:
    code: str
    title: str
    due: date
    place: str = ""
    note: str = ""
    basis: str = ""
    provenance: str = "sourced"
    expert: bool = False
    confidence: float = 0.9
    seg: T.Seg | None = None  # 근거가 된 원문 문장 (derived 는 None)
    mark: tuple[int, int] | None = None  # seg.text 안에서 강조할 자리(날짜 또는 규칙)
    anchor: dict | None = None  # 재계산용 {key, label, date, days|months|rule}
    en: str = ""  # 영어 제목
    order: int = field(default=0)


# 원문에 날짜가 적힌 문장 → 무엇을 하는 기한인지 (위에서부터 먼저 맞는 것)
TASKS: tuple[tuple[str, str, str, str], ...] = (
    (r"전입\s*신고", "전입신고", "Move-in registration", "주민센터 또는 정부24"),
    (r"확정\s*일자", "확정일자 받기", "Get the fixed-date stamp", "주민센터 또는 인터넷등기소"),
    (r"보증\s*보험|반환\s*보증", "전세보증보험 가입", "Deposit guarantee insurance", "HUG·HF·SGI"),
    (r"잔금", "잔금 지급", "Pay the balance", ""),
    (r"중도금", "중도금 지급", "Pay the interim amount", ""),
    (r"계약금", "계약금 지급", "Pay the down payment", ""),
    (r"해명|소명", "소명자료 회신", "Reply with explanation documents", ""),
    (r"의견\s*(을)?\s*제출|의견서", "의견 제출", "Submit your opinion", ""),
    (r"신청\s*(기간|기한|마감)|접수\s*(기간|기한|마감)|모집\s*기간", "신청·접수 마감", "Application deadline", ""),
    (r"납부\s*기한|납기|납부|납입", "납부", "Payment", ""),
    (r"제출", "자료 제출", "Submit documents", ""),
    (r"회신|답변", "회신", "Reply", ""),
    (r"인도|입주", "입주(집 넘겨받기)", "Move in (handover)", ""),
    (r"명도|퇴거|퇴실|반환", "집 비우기·반환", "Move out / return", ""),
    (r"갱신", "갱신 통지", "Renewal notice", ""),
    (r"해지|해제", "해지 통지", "Termination notice", ""),
    (r"신고", "신고", "Report / filing", ""),
    (r"지급", "지급", "Payment", ""),
)
_DEADLINE = re.compile(r"까지|기한|마감|납기|이내|만료")


def _first_date(seg: T.Seg, today: date, after: int = 0) -> T.DateHit | None:
    hits = [h for h in T.find_dates(seg.text, today) if h.start >= after]
    return hits[0] if hits else None


def _last_date(seg: T.Seg, today: date) -> T.DateHit | None:
    hits = T.find_dates(seg.text, today)
    return hits[-1] if hits else None


def _find(ctx: Ctx, pattern: str) -> tuple[T.Seg, re.Match[str]] | None:
    rx = re.compile(pattern)
    for seg in ctx.segs:
        m = rx.search(seg.text)
        if m:
            return seg, m
    return None


def _fact(ctx: Ctx, key: str, label: str, value: str, seg: T.Seg | None, raw: object) -> None:
    ctx.facts.setdefault(key, Fact(key, label, value, seg, raw))


def _date_fact(ctx: Ctx, key: str, label: str, seg: T.Seg, hit: T.DateHit) -> None:
    _fact(ctx, key, label, f"{hit.day.year}. {hit.day.month}. {hit.day.day}.", seg, hit.day)


def _plus(d: date, days: int) -> date:
    return T.next_weekday(d + timedelta(days=days))


# ---------------------------------------------------------------- 유형별 사실(기준일·금액) 읽기
def read_facts(ctx: Ctx) -> None:
    t = ctx.doc_type
    if t == "lease":
        _lease_facts(ctx)
    elif t == "registry":
        pass
    elif t in ("tax_notice", "bill"):
        found = _find(ctx, r"납부\s*기한|납기\s*(내|일)?|납부\s*마감")
        if found:
            seg, m = found
            hit = _first_date(seg, ctx.today, m.start())
            if hit:
                _date_fact(ctx, "pay_due", "납부기한", seg, hit)
        name = _find(
            ctx,
            r"(부가가치세|종합소득세|원천세|법인세|지방소득세|재산세|자동차세|주민세|관리비|과태료|[가-힣]{2,6}요금)",
        )
        if name:
            _fact(ctx, "tax_name", "세목·항목", name[1].group(1), name[0], name[1].group(1))
        amt = _find(ctx, r"(납부할\s*세액|고지\s*세액|납부\s*금액|청구\s*금액|합계)")
        if amt:
            after = [a for a in T.find_amounts(amt[0].text) if a.start >= amt[1].start()]
            if after:  # 금액은 원문 표기 그대로 (다시 쓰면 대조할 수 없다)
                _fact(ctx, "amount", "금액", amt[0].text[after[0].start : after[0].end], amt[0], after[0].value)
    elif t == "official_letter":
        org = re.compile(
            r"^\W{0,2}([가-힣]{1,8}(?:세무서|국세청|노동청|노동지청|지청|구청|시청|군청|공단|위원회))장?(?=\s|\(|$)"
        )
        senders = [(sg, om) for sg in ctx.segs if (om := org.match(sg.text))]
        if senders:
            sg, om = senders[-1]  # 맨 아래 발신 명의
            _fact(ctx, "sender", "보낸 곳", om.group(1), sg, om.group(1))
        for key, label, rx in (
            ("docno", "문서번호", r"문서\s*번호\s*[:：]?\s*([^\s].{2,24}?)(?=\s{2,}|\s시행|$)"),
            ("subject", "제목", r"^제\s*목\s*[:：]?\s*(.{2,40})"),
        ):
            f = _find(ctx, rx)
            if f:
                _fact(ctx, key, label, f[1].group(1).strip(), f[0], f[1].group(1).strip())
        issued = _find(ctx, r"시행\s*(일|일자)?\s*[:：]?")
        if issued:
            hit = _first_date(issued[0], ctx.today, issued[1].start())
            if hit:
                _date_fact(ctx, "issued", "시행일", issued[0], hit)
    elif t == "labor_contract":
        f = _find(ctx, r"근로\s*개시일|입사일|근로계약\s*기간|계약\s*기간")
        if f:
            hit = _first_date(f[0], ctx.today, f[1].start())
            if hit:
                _date_fact(ctx, "start", "근로개시일", f[0], hit)
    elif t == "grant_notice":
        f = _find(ctx, r"(신청|접수|모집)\s*(기간|기한|마감)")
        if f:
            hit = _last_date(f[0], ctx.today)
            if hit:
                _date_fact(ctx, "apply_end", "접수 마감", f[0], hit)


def _lease_facts(ctx: Ctx) -> None:
    today = ctx.today
    for seg in ctx.segs:
        txt = seg.text
        if "deposit" not in ctx.facts:
            for m in re.finditer(r"보증금", txt):
                after = [a for a in T.find_amounts(txt) if 0 <= a.start - m.end() < 6]
                if after:
                    _fact(ctx, "deposit", "보증금", txt[after[0].start : after[0].end], seg, after[0].value)
                    break
        if "rent" not in ctx.facts:
            for m in re.finditer(r"(차임|월세|월\s*임대료)", txt):
                after = [a for a in T.find_amounts(txt) if 0 <= a.start - m.end() < 6]
                if after:
                    _fact(ctx, "rent", "월세", txt[after[0].start : after[0].end], seg, after[0].value)
                    break
        if "balance" not in ctx.facts:
            mb = re.search(r"잔금", txt)
            if mb and not re.search(r"잔금\s*(지급일|일)\s*(다음|익일|까지|전)", txt):
                hit = _first_date(seg, today, mb.start())
                if hit:
                    _date_fact(ctx, "balance", "잔금일", seg, hit)
        if "term_end" not in ctx.facts:
            mt = re.search(r"임대차\s*기간|계약\s*기간|임대\s*기간", txt)
            hits = T.find_dates(txt, today)
            if mt and hits:
                _date_fact(ctx, "term_end", "계약 만료일", seg, hits[-1])
                if len(hits) >= 2:
                    _date_fact(ctx, "term_start", "계약 시작일", seg, hits[0])
        if "handover" not in ctx.facts:
            mh = re.search(r"인도|입주", txt)
            if mh and (seg.section != "특약" or re.search(r"입주(하는|한다|일)", txt)):
                hits = T.find_dates(txt, today)
                near = [h for h in hits if abs(h.start - mh.start()) < 40]
                if near:
                    _date_fact(ctx, "handover", "입주(인도)일", seg, near[0])
    # 계약일: 날짜만 있는 짧은 줄(서명란 위) 또는 '계약일' 표기
    for seg in reversed(ctx.segs):
        hits = T.find_dates(seg.text, today)
        if hits and (len(seg.text) <= 24 or re.search(r"계약\s*(일|체결일)", seg.text)):
            _date_fact(ctx, "contract", "계약일", seg, hits[0])
            break
    if "term_start" not in ctx.facts and "handover" in ctx.facts:
        h = ctx.facts["handover"]
        ctx.facts["term_start"] = Fact("term_start", "계약 시작일", h.value, h.seg, h.raw)


# ---------------------------------------------------------------- 기한 만들기
def extract(ctx: Ctx) -> list[Draft]:
    out: list[Draft] = []
    t = ctx.doc_type
    if t == "lease":
        out += _lease(ctx)
    elif t in ("tax_notice", "bill"):
        out += _payment(ctx)
    elif t == "official_letter":
        out += _letter(ctx)
    elif t == "labor_contract":
        out += _labor(ctx)
    elif t == "grant_notice":
        out += _grant(ctx)
    if t != "registry":
        out += _explicit(ctx, out)
        out += _computed(ctx, out)
    # 이미 한참 지난 날짜는 할 일이 아니다 (예전에 맺은 계약서를 넣은 경우):
    # 원문 날짜는 30일, 계산한 날짜는 14일 지난 것까지만 남긴다
    keep = []
    for d in out:
        grace = 30 if d.provenance == "sourced" else 14
        if d.due >= ctx.today - timedelta(days=grace):
            keep.append(d)
    for i, d in enumerate(keep):
        if d.confidence < 0.5:
            d.expert = True
        d.order = i
    return sorted(keep, key=lambda d: (d.due, d.order))


def _d(fact: Fact | None) -> date | None:
    return fact.raw if fact is not None and isinstance(fact.raw, date) else None


def _sourced(code: str, title: str, en: str, fact: Fact, **kw: object) -> Draft:
    seg = fact.seg
    assert seg is not None and isinstance(fact.raw, date)
    hits = [h for h in T.find_dates(seg.text, fact.raw) if h.day == fact.raw]
    mark = (hits[0].start, hits[0].end) if hits else None
    full = hits[0].full if hits else True
    d = Draft(code, title, fact.raw, basis=seg.clause, seg=seg, mark=mark, en=en, confidence=0.9 if full else 0.6)
    if not full:
        d.note = "연도는 문서에 없어 추정했어요. "
    for k, v in kw.items():
        setattr(d, k, (d.note + str(v)) if k == "note" else v)
    return d


def _lease(ctx: Ctx) -> list[Draft]:
    f = ctx.facts
    out: list[Draft] = []
    balance, handover, contract, end = (
        _d(f.get("balance")),
        _d(f.get("handover")),
        _d(f.get("contract")),
        _d(f.get("term_end")),
    )
    if balance and "balance" in f and balance >= ctx.today:
        out.append(
            _sourced(
                "lease.balance",
                "잔금 지급",
                "Pay the balance",
                f["balance"],
                note="보내기 전에 등기부를 다시 떼어 보세요.",
            )
        )
    # 전입신고: 원문에 날짜가 있으면 그 날짜(sourced), 없으면 입주일 + 14일(derived)
    move = _find(ctx, r"전입\s*신고")
    move_hit = _first_date(move[0], ctx.today) if move else None
    base = handover or balance
    move_due: date | None = None
    if move and move_hit and _DEADLINE.search(move[0].text):
        move_due = move_hit.day
        out.append(
            Draft(
                "lease.move_in",
                "전입신고",
                move_due,
                place="주민센터 또는 정부24",
                note="확정일자와 같은 날 받으세요.",
                basis=move[0].clause,
                seg=move[0],
                mark=(move_hit.start, move_hit.end),
                confidence=0.9 if move_hit.full else 0.6,
                en="Move-in registration",
            )
        )
    elif base:
        move_due = _plus(base, 14)
        out.append(
            Draft(
                "lease.move_in",
                "전입신고",
                move_due,
                place="주민센터 또는 정부24",
                note="새 집에 들어간 날부터 14일 안에 해야 해요. 잔금 치른 날 바로 하는 것이 안전해요.",
                basis="주민등록법 제16조(전입한 날부터 14일 이내)" + GENERAL,
                provenance="derived",
                confidence=0.6,
                anchor={"key": "move_in", "label": "입주(전입)일", "date": base.isoformat(), "days": 14},
                en="Move-in registration",
            )
        )
    if move_due:
        out.append(
            Draft(
                "lease.fixed_date",
                "확정일자 받기",
                move_due,
                place="주민센터 또는 인터넷등기소",
                note="전입신고와 같은 날 · 계약서 원본 지참. 날짜가 원문에 없어 전입신고 기한에 맞췄어요.",
                basis="주택임대차보호법 제3조의2(확정일자와 우선변제)" + GENERAL,
                provenance="derived",
                confidence=0.6,
                anchor=(
                    {"key": "move_in", "label": "입주(전입)일", "date": base.isoformat(), "days": 14}
                    if base and not (move and move_hit)
                    else None
                ),
                en="Get the fixed-date stamp",
            )
        )
    deposit, rent = f.get("deposit"), f.get("rent")
    over = (deposit is not None and int(deposit.raw) > 60_000_000) or (rent is not None and int(rent.raw) > 300_000)  # type: ignore[call-overload]
    if contract and over:
        out.append(
            Draft(
                "lease.report",
                "주택 임대차 계약 신고",
                _plus(contract, 30),
                place="주민센터 또는 부동산거래관리시스템",
                note="보증금 6천만원 또는 월세 30만원을 넘으면 계약한 날부터 30일 안에 신고해요. "
                "지역에 따라 대상이 아닐 수 있고, "
                "전입신고 때 계약서를 내면 함께 처리될 수 있어요.",
                basis="부동산 거래신고 등에 관한 법률 제6조의2" + GENERAL,
                provenance="derived",
                confidence=0.55,
                anchor={"key": "contract", "label": "계약일", "date": contract.isoformat(), "days": 30},
                en="Report the lease contract",
            )
        )
    start = base or contract
    if deposit is not None and int(deposit.raw) >= 50_000_000 and start:  # type: ignore[call-overload]
        out.append(
            Draft(
                "lease.guarantee",
                "전세보증보험 가입 검토",
                _plus(start, 14),
                place="HUG·HF·SGI 중 택1",
                note="법으로 정한 기한이 아니라 권장 시점이에요. 가입 조건(집값 대비 보증금·먼저 잡힌 대출)이 "
                "기관마다 달라 등기부의 근저당을 먼저 확인하세요.",
                basis="법정 기한 아님 — 권장 시점",
                provenance="derived",
                expert=True,
                confidence=0.35,
                anchor={"key": "move_in", "label": "입주(전입)일", "date": start.isoformat(), "days": 14},
                en="Consider deposit guarantee insurance",
            )
        )
    if end and "term_end" in f:
        open_from = T.add_months(end, -6)
        out.append(
            Draft(
                "lease.renewal",
                "계약 갱신 여부 통지 마감",
                T.add_months(end, -2),
                note=f"만료 6개월 전({T.fmt_date(open_from)})부터 2개월 전까지 더 살겠다거나 나가겠다고 알려요. "
                "문자·내용증명처럼 기록이 남게 하세요.",
                basis="주택임대차보호법 제6조 · 제6조의3" + GENERAL,
                provenance="derived",
                confidence=0.6,
                anchor={"key": "term_end", "label": "계약 만료일", "date": end.isoformat(), "months": -2},
                en="Deadline to give renewal notice",
            )
        )
        out.append(
            _sourced(
                "lease.end",
                "계약 만료 · 보증금 반환",
                "Contract ends · deposit returned",
                f["term_end"],
                note="집을 비워 주는 날 보증금을 돌려받아요. 못 받으면 임차권등기명령을 알아보세요.",
            )
        )
    return out


def _payment(ctx: Ctx) -> list[Draft]:
    f = ctx.facts
    if "pay_due" not in f:
        return []
    name = f["tax_name"].value if "tax_name" in f else ""
    tax = ctx.doc_type == "tax_notice"
    amount = f"납부할 금액 {f['amount'].value}. " if "amount" in f else ""
    return [
        _sourced(
            "tax.pay" if tax else "bill.pay",
            f"{name} 납부 (고지서)".strip() if name else "납부 (고지서)",
            f"Pay {name}".strip() if name else "Payment",
            f["pay_due"],
            place="홈택스·손택스 · 은행 · 가상계좌" if tax else "",
            note=amount + "고지서의 납부기한 기준이에요.",
            basis="고지서의 납부기한 (원문)",
        )
    ]


def _letter(ctx: Ctx) -> list[Draft]:
    found = _find(ctx, r"(제출|회신|소명|해명|의견\s*제출)\s*(기한|기일|마감)|(까지).{0,20}(제출|회신|소명|해명)")
    if not found:
        return []
    seg, _m = found
    hit = _first_date(seg, ctx.today)
    if not hit:
        return []
    f = ctx.facts
    sender = f["sender"].value.strip() if "sender" in f else ""
    how = _find(ctx, r"제출\s*방법\s*[:：]?\s*(.{2,40})")
    notes = [f"공문 번호 {f['docno'].value}" if "docno" in f else "", f["subject"].value if "subject" in f else ""]
    return [
        Draft(
            "letter.reply",
            f"{sender} 소명자료 회신".strip()
            if re.search(r"소명|해명", ctx.text)
            else f"{sender} 자료 제출·회신".strip(),
            hit.day,
            place=how[1].group(1).strip().rstrip(".") if how else (sender or "보낸 기관"),
            note=" · ".join(n for n in notes if n) + ". 무엇으로 어떻게 답할지는 세무사·노무사와 상의하세요.",
            basis=seg.clause or "공문 '제출기한'",
            seg=seg,
            mark=(hit.start, hit.end),
            expert=True,
            confidence=0.9 if hit.full else 0.6,
            en="Reply to the official request",
        )
    ]


def next_month_15(start: date) -> date:
    return T.next_weekday(T.add_months(start.replace(day=1), 1).replace(day=15))


def _labor(ctx: Ctx) -> list[Draft]:
    start = _d(ctx.facts.get("start"))
    if not start:
        return []
    anchor = {"key": "start", "label": "입사일(근로개시일)", "date": start.isoformat()}
    return [
        Draft(
            "labor.deliver",
            "근로계약서 교부 (한 부씩 나눠 갖기)",
            start,
            note="서명한 계약서를 근로자에게 줘야 해요. 일을 시작하는 날까지 주는 것이 안전해요.",
            basis="근로기준법 제17조 제2항" + GENERAL,
            provenance="derived",
            confidence=0.6,
            anchor={**anchor, "days": 0},
            en="Give the worker a copy of the contract",
        ),
        Draft(
            "labor.insurance",
            "4대보험 취득신고 (신규 직원)",
            next_month_15(start),
            place="4대보험정보연계센터",
            note="입사일 다음 달 15일까지예요. 건강보험은 입사일부터 14일 이내라 더 빠를 수 있어요.",
            basis="국민연금·고용·산재보험 자격취득 신고" + GENERAL,
            provenance="derived",
            confidence=0.6,
            anchor={**anchor, "rule": "next_month_15"},
            en="Report the new worker for social insurance",
        ),
    ]


def _grant(ctx: Ctx) -> list[Draft]:
    f = ctx.facts
    if "apply_end" not in f:
        return []
    seg = f["apply_end"].seg
    assert seg is not None
    tm = re.search(r"(\d{1,2})\s*[:시]\s*(\d{2})?\s*(분)?\s*까지", seg.text)
    notes = []
    if tm:
        notes.append(f"마감 시각 {int(tm.group(1)):02d}:{tm.group(2) or '00'}")
    if re.search(r"선착순|예산\s*소진|조기\s*마감", ctx.text):
        notes.append("예산이 떨어지면 더 일찍 끝날 수 있어요")
    notes.append("제외 대상과 숫자 조건을 먼저 확인하세요")
    how = _find(ctx, r"(접수|신청)\s*방법\s*[:：]?\s*(.{2,40})")
    return [
        _sourced(
            "grant.apply",
            "지원사업 접수 마감",
            "Application deadline",
            f["apply_end"],
            place=how[1].group(2).strip().rstrip(".") if how else "",
            note=" · ".join(notes) + ".",
        )
    ]


def _taken(drafts: list[Draft], seg: T.Seg, day: date) -> bool:
    """같은 문장에서 같은 날짜로 이미 만든 기한이 있는가 (날짜만 같은 다른 기한은 중복이 아니다)."""
    return any(d.seg is not None and d.seg.start == seg.start and d.due == day for d in drafts)


def _task(text: str) -> tuple[str, str, str]:
    for rx, title, en, place in TASKS:
        if re.search(rx, text):
            return title, en, place
    return "기한 (원문 확인)", "Deadline (check the original)", ""


def _explicit(ctx: Ctx, have: list[Draft]) -> list[Draft]:
    """유형 규칙이 놓친, 원문에 날짜가 적힌 기한 문장."""
    out: list[Draft] = []
    floor = ctx.today - timedelta(days=30)
    for seg in ctx.segs:
        if not _DEADLINE.search(seg.text) or len(seg.text) < 8:
            continue
        hits = T.find_dates(seg.text, ctx.today)
        if not hits:
            continue
        # '○○까지'가 붙은 날짜를 먼저, 범위('A ~ B')면 뒤쪽 날짜
        until = [h for h in hits if re.match(r"\s*(?:\d{1,2}\s*[:시]\s*\d{0,2}\s*분?\s*)?(까지|限)", seg.text[h.end :])]
        hit = until[0] if until else hits[-1]
        if hit.day < floor or _taken(have + out, seg, hit.day):
            continue
        if any(d.seg is not None and d.seg.start == seg.start for d in have):
            continue  # 이 문장은 이미 유형 규칙이 다뤘다
        title, en, place = _task(seg.text)
        out.append(
            Draft(
                f"gen.date.{len(out) + 1}",
                title,
                hit.day,
                place=place,
                note="" if hit.full else "연도는 문서에 없어 추정했어요.",
                basis=seg.clause,
                seg=seg,
                mark=(hit.start, hit.end),
                confidence=0.75 if hit.full else 0.55,
                en=en,
            )
        )
        if len(out) >= 6:
            break
    return out


_ANCHORS: tuple[tuple[str, str, str], ...] = (
    (r"계약\s*(체결)?\s*일", "contract", "계약일"),
    (r"잔금\s*(지급)?\s*일", "balance", "잔금일"),
    (r"(입주|인도)\s*일", "handover", "입주(인도)일"),
    (r"(받은|수령한|송달\s*받은|도달한|통지\s*받은)\s*날", "issued", "문서 날짜"),
    (r"(근로\s*개시일|입사일)", "start", "입사일"),
)


def _computed(ctx: Ctx, have: list[Draft]) -> list[Draft]:
    """'계약일로부터 30일 이내' 처럼 규칙은 원문에 있고 날짜는 계산해야 하는 기한."""
    out: list[Draft] = []
    for seg in ctx.segs:
        m = re.search(r"(부터|로부터|후)\s*(\d{1,3})\s*(일|개월)\s*(이내|내에|안에|내)", seg.text)
        if not m or T.find_dates(seg.text, ctx.today):
            continue
        if ctx.doc_type == "tax_notice" and re.search(r"이의신청|심사청구|심판청구", seg.text):
            continue  # 불복 기간은 '받은 날'을 모른다 — 위험 신호(tax.objection)로만 알린다
        for rx, key, label in _ANCHORS:
            if not re.search(rx, seg.text[: m.end()]):
                continue
            base = _d(ctx.facts.get(key))
            if not base:
                break
            n = int(m.group(2))
            due = T.next_weekday(T.add_months(base, n) if m.group(3) == "개월" else base + timedelta(days=n))
            if _taken(have + out, seg, due):
                break
            title, en, place = _task(seg.text)
            unknown_receipt = key == "issued"
            anchor = {"key": key, "label": label, "date": base.isoformat()}
            anchor["months" if m.group(3) == "개월" else "days"] = n  # type: ignore[assignment]
            out.append(
                Draft(
                    f"gen.rule.{len(out) + 1}",
                    title,
                    due,
                    place=place,
                    note=(
                        "받은 날을 알 수 없어 문서 날짜부터 세었어요. 실제로 받은 날 기준으로 다시 확인하세요."
                        if unknown_receipt
                        else f"{label}({T.fmt_date(base)})부터 {n}{m.group(3)}로 계산한 날짜예요."
                    ),
                    basis=seg.clause,
                    seg=seg,
                    mark=(m.start(2), m.end()),
                    provenance="computed",
                    confidence=0.4 if unknown_receipt else 0.65,
                    anchor=anchor,
                    en=en,
                )
            )
            break
    return out


def recompute(anchor: dict, new_date: date) -> date | None:
    """기준일이 바뀌면 다시 계산한다 (기한 재계산)."""
    if anchor.get("rule") == "next_month_15":
        return next_month_15(new_date)
    if "months" in anchor:
        due = T.add_months(new_date, int(anchor["months"]))
        return due if int(anchor["months"]) < 0 else T.next_weekday(due)
    if "days" in anchor:
        days = int(anchor["days"])
        return new_date if days == 0 else _plus(new_date, days)
    return None
