"""위험 규칙 (BMC 핵심 자원 '위험 규칙 DB'): 문서 유형별로 '서명·납부 전에 확인할 지점'을 원문에서 찾는다.

- 규칙은 결정적이다(정규식·간단한 계산). LLM을 부르지 않는다.
- 하는 일은 '여기를 확인하세요'까지. 조항을 어떻게 고쳐 쓸지(보완 문구)나 분쟁 시나리오는 Next Phase 범위라 만들지 않는다.
- 근거(basis)는 전문가 검수 전이다 — 화면이 그렇게 표시한다. 확신도는 규칙마다 다르고, '없어서 생기는 신호'는 낮다.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from app.docs import text as T

# 연도별 최저임금 시급(원). 표에 없는 해는 최저임금 규칙을 건너뛴다.
MIN_WAGE = {2025: 10_030, 2026: 10_320}
MONTHLY_HOURS = 209  # 주 40시간 + 주휴 기준 월 환산 시간


@dataclass
class Ctx:
    text: str
    segs: list[T.Seg]
    today: date
    doc_type: str
    facts: dict[str, "Fact"] = field(default_factory=dict)


@dataclass(frozen=True)
class Fact:
    key: str
    label: str
    value: str
    seg: T.Seg | None = None
    raw: object = None  # 계산에 쓰는 값 (date · int)


@dataclass(frozen=True)
class Hit:
    seg: T.Seg | None  # None = 문서에 '없어서' 생긴 신호
    key: tuple[int, int] | None = None  # seg.text 안에서 규칙이 걸린 자리
    params: dict[str, str] = field(default_factory=dict)
    more: int = 0  # 같은 신호가 더 있는 곳 수


@dataclass(frozen=True)
class Rule:
    code: str
    severity: str  # high | mid | low | info
    title: str
    easy: str  # 쉬운 설명
    detail: str  # '자세히' 수준에서 덧붙이는 설명
    action: str  # 확인할 것(물어볼 것) — 고쳐 쓸 문구가 아니다
    basis: str  # 근거 법령·관행 ('' 이면 원문 조항만)
    en: tuple[str, str, str]  # (title, explanation, what to check)
    pattern: str = ""
    confidence: float = 0.8
    fn: Callable[[Ctx], list[Hit]] | None = None
    expert: bool = False  # 대응이 전문 영역


def _weight(seg: T.Seg) -> float:
    """발췌로 보여 줄 가치: 금액·날짜가 있고 문장다운 것을 먼저, 제목·수신 줄은 뒤로."""
    w = min(len(seg.text), 80) / 80
    if T.find_amounts(seg.text):
        w += 2
    if re.search(r"\d{4}\s*[.년]\s*\d{1,2}", seg.text):
        w += 1
    if re.match(r"\s*(제\s*목|수\s*신|문서\s*번호)", seg.text):
        w -= 3
    return w


def _search(ctx: Ctx, pattern: str, skip: str = "") -> list[Hit]:
    rx = re.compile(pattern)
    hits = []
    for seg in ctx.segs:
        m = rx.search(seg.text)
        if m and not (skip and re.search(skip, seg.text)):
            hits.append(Hit(seg, (m.start(), m.end())))
    if len(hits) > 1:
        best = max(hits, key=lambda h: _weight(h.seg) if h.seg else 0)  # 같으면 먼저 나온 것
        return [Hit(best.seg, best.key, best.params, len(hits) - 1)]
    return hits


# ====================================================================== 임대차계약서
def _rent_increase(ctx: Ctx) -> list[Hit]:
    rx = re.compile(
        r"(\d{1,2}(?:\.\d)?)\s*(?:%|퍼센트).{0,14}(?:인상|증액)|(?:인상|증액).{0,14}?(\d{1,2}(?:\.\d)?)\s*(?:%|퍼센트)"
    )
    for seg in ctx.segs:
        m = rx.search(seg.text)
        if m and re.search(r"차임|월세|보증금|임대료", seg.text):
            pct = float(m.group(1) or m.group(2))
            if pct > 5:
                return [Hit(seg, (m.start(), m.end()), {"pct": f"{pct:g}"})]
    return []


_NAME = r"([가-힣]{2,4})"
_NOT_NAME = {"성명", "주소", "주민", "서명", "임차", "본인", "소유", "대리", "동의", "이름", "연락", "전화"}


def _account_holder(ctx: Ctx) -> list[Hit]:
    """보증금 계좌의 예금주가 임대인 이름과 다른지. 이름을 잘못 끊어 읽을 수 있어, 한쪽이 다른 쪽으로 시작하면 같은 사람으로 본다."""
    lessors: list[str] = []
    for seg in ctx.segs:
        # '임대인: 김가상 (서명)' · '임대인 김가상과 임차인 …' — 이름 뒤의 조사(과·와·은·는)는 이름이 아니다
        for m in re.finditer(
            r"임대인\s*(?:\(?갑\)?)?\s*(?:성명|이름)?\s*[:：]?\s*([가-힣]{2,4}?)(?=\s|\(|$|,|과\s|와\s|은\s|는\s)",
            seg.text,
        ):
            if m.group(1) not in _NOT_NAME:
                lessors.append(m.group(1))
    if not lessors:
        return []
    for seg in ctx.segs:
        hm = re.search(rf"예금주\s*[:：]?\s*{_NAME}", seg.text)
        if not hm:
            continue
        holder = hm.group(1)
        if any(holder.startswith(name) or name.startswith(holder) for name in lessors):
            return []
        lessor = max(lessors, key=lambda n: (lessors.count(n), len(n)))
        return [Hit(seg, (hm.start(), hm.end()), {"holder": holder, "lessor": lessor})]
    return []


def _maintenance(ctx: Ctx) -> list[Hit]:
    for seg in ctx.segs:
        m = re.search(r"관리비", seg.text)
        if m and not T.find_amounts(seg.text) and not re.search(r"없음|포함", seg.text):
            return [Hit(seg, (m.start(), m.end()))]
    return []


def _short_term(ctx: Ctx) -> list[Hit]:
    start, end = ctx.facts.get("term_start"), ctx.facts.get("term_end")
    if start and end and isinstance(start.raw, date) and isinstance(end.raw, date):
        days = (end.raw - start.raw).days
        if 0 < days < 720:
            return [Hit(end.seg, None, {"months": str(round(days / 30.4))})]
    return []


_FREEZE = r"(근저당|저당|담보|새로운\s*권리|권리\s*변동|소유권\s*변동).{0,40}(설정하지\s*(않|아니)|하지\s*않기로|하지\s*아니|금지|유지)"


def _no_freeze(ctx: Ctx) -> list[Hit]:
    has_deposit = "deposit" in ctx.facts
    if has_deposit and len(ctx.text) > 300 and not re.search(_FREEZE, ctx.text):
        return [Hit(None)]
    return []


def _direct_deal(ctx: Ctx) -> list[Hit]:
    if (
        len(ctx.text) > 400
        and "deposit" in ctx.facts
        and not re.search(r"공인중개사|중개업|중개대상물|중개\s*보수|중개사무소", ctx.text)
    ):
        return [Hit(None)]
    return []


LEASE: tuple[Rule, ...] = (
    Rule(
        "lease.account_holder",
        "high",
        "보증금 받는 계좌의 예금주가 임대인과 달라 보여요",
        "계약서의 임대인은 {lessor}인데, 돈을 보내는 계좌의 예금주는 {holder}로 적혀 있어요. 집주인이 아닌 사람 계좌로 보증금을 보내면 나중에 돌려받기 어려울 수 있어요.",
        "대리인·가족·중개사 계좌로 보내 달라는 요청은 전세 사기에서 자주 나오는 모습이에요. 임대인 본인 명의 계좌인지, 다르다면 왜 다른지 기록으로 남기세요.",
        "보내기 전에 물어보세요: 예금주가 임대인 본인인가요? 아니라면 왜 다른 사람 계좌인가요?",
        "",
        (
            "The account holder for the deposit differs from the landlord",
            "The landlord on the contract is {lessor}, but the bank account holder is {holder}. Sending your deposit to someone other than the owner can make it hard to get back.",
            "Before paying, ask: is the account in the landlord's own name? If not, why?",
        ),
        fn=_account_holder,
        confidence=0.6,
    ),
    Rule(
        "lease.repair_all_tenant",
        "high",
        "모든 수리비를 임차인이 내도록 적혀 있어요",
        "고장 나거나 낡아서 생기는 수리는 보통 집주인이 해야 하는데, 이 문장은 이유와 상관없이 전부 세입자가 내라고 해요. 보일러·배관 같은 큰 수리까지 떠안을 수 있어요.",
        "법은 임대인이 집을 쓸 수 있는 상태로 유지할 의무를 둡니다. 특약으로 작은 수리를 임차인에게 넘길 수는 있지만, 큰 수리까지 넘기는 문구는 범위가 다퉈질 수 있는 지점이에요.",
        "서명 전에 물어보세요: 보일러·누수·배관처럼 큰 수리도 제가 내나요? 어디까지가 제 부담인가요?",
        "민법 제623조(임대인의 수선 의무)",
        (
            "The tenant pays for ALL repairs",
            "Normally the landlord fixes things that break from age or defects. This sentence makes you pay for everything, whatever the cause — possibly even the boiler or pipes.",
            "Before signing, ask: do I also pay for big repairs like the boiler, leaks or pipes? Where is the limit?",
        ),
        pattern=r"(수리|수선|보수|하자).{0,30}(모두|전부|일체|모든|불문).{0,24}임차인.{0,14}(부담|책임)"
        r"|(모든|일체의?|전부).{0,14}(수리|수선|보수).{0,24}임차인.{0,14}(부담|책임)"
        r"|임차인.{0,14}(모든|일체의?).{0,12}(수리|수선|보수).{0,12}(부담|책임)",
    ),
    Rule(
        "lease.deposit_conditional",
        "high",
        "보증금을 '새 임차인이 구해진 뒤'에 돌려준다고 적혀 있어요",
        "계약이 끝나도 다음 세입자가 들어올 때까지 보증금을 못 받을 수 있다는 뜻이에요. 언제 돌려받는지 날짜가 정해져 있지 않아요.",
        "임대차가 끝나면 집을 비워 주는 것과 보증금을 돌려받는 것은 같은 때에 이뤄지는 것이 원칙이에요. 돌려받는 때를 다른 일에 걸어 두면 이사 일정과 다음 집 잔금이 묶일 수 있어요.",
        "서명 전에 물어보세요: 새 세입자가 안 구해져도 언제까지는 돌려주시나요?",
        "민법 제536조(동시이행) · 주택임대차보호법 제3조의3(임차권등기명령)",
        (
            "The deposit is returned only 'after a new tenant is found'",
            "Even after the contract ends you may not get your deposit until someone else moves in. No return date is fixed.",
            "Before signing, ask: if no new tenant is found, by what date will you return it?",
        ),
        pattern=r"보증금.{0,40}(새로운?\s*임차인|다음\s*임차인|후속\s*임차인|신규\s*임차인|새\s*세입자|다음\s*세입자).{0,30}(후|뒤|때|되면|시).{0,24}(반환|돌려|지급)"
        r"|(새로운?\s*임차인|다음\s*임차인|후속\s*임차인|새\s*세입자).{0,40}보증금.{0,24}(반환|돌려|지급)",
    ),
    Rule(
        "lease.renewal_waiver",
        "high",
        "계약갱신요구권을 쓰지 않기로 한다는 문장이 있어요",
        "세입자는 한 번 더 살겠다고 요구할 권리가 있는데, 이 문장은 그 권리를 포기하라는 내용이에요.",
        "주택 임차인은 계약이 끝나기 6개월 전부터 2개월 전까지 한 차례 갱신을 요구할 수 있고, 이 법에 어긋나면서 임차인에게 불리한 약정은 효력이 없다고 정해져 있어요. 그래도 문장이 있으면 다툼의 씨앗이 됩니다.",
        "서명 전에 물어보세요: 이 문장을 꼭 넣어야 하나요? 넣는 이유가 무엇인가요?",
        "주택임대차보호법 제6조의3 · 제10조(임차인에게 불리한 약정)",
        (
            "A clause says you give up your right to renew",
            "Tenants have a right to ask for one more term. This sentence asks you to give that right up.",
            "Before signing, ask: why is this sentence needed?",
        ),
        pattern=r"(갱신\s*요구권?|갱신\s*청구권?).{0,30}(행사하지\s*(않|아니)|포기|없는\s*것으로|청구하지\s*(않|아니)|하지\s*않기로)",
    ),
    Rule(
        "lease.strict_default",
        "mid",
        "월세를 한 번만 밀려도 바로 해지할 수 있다고 적혀 있어요",
        "법은 두 달치 월세가 밀렸을 때 해지할 수 있다고 하는데, 이 문장은 한 번만 늦어도 나가야 한다고 해요.",
        "차임 연체로 해지하려면 연체액이 2기분에 이르러야 하고, 이보다 임차인에게 불리한 약정은 효력이 없다고 정해져 있어요.",
        "서명 전에 물어보세요: 법에 있는 기준(2기 연체)대로 적을 수 있나요?",
        "민법 제640조 · 제652조(임차인에게 불리한 약정)",
        (
            "One late rent payment lets the landlord end the contract",
            "The law allows termination when two months of rent are unpaid. This sentence says a single late payment is enough.",
            "Before signing, ask: can this follow the legal standard (two unpaid periods)?",
        ),
        pattern=r"(1\s*기|1\s*회|한\s*번|한\s*차례|1\s*개월|1회라도).{0,16}(연체|미납|체납).{0,34}(해지|퇴거|명도|해제)",
    ),
    Rule(
        "lease.rent_increase",
        "mid",
        "월세·보증금을 {pct}% 올릴 수 있다고 적혀 있어요",
        "살고 있는 동안 올릴 수 있는 한도는 5%인데, 이 문장은 {pct}%를 말해요.",
        "계약 기간 중이거나 갱신할 때 올릴 수 있는 차임·보증금은 5%를 넘지 못해요. 새로 계약을 맺는 경우에는 이 한도가 적용되지 않을 수 있어 어떤 때의 인상인지 확인이 필요해요.",
        "서명 전에 물어보세요: 언제, 무엇을 기준으로 {pct}%인가요?",
        "주택임대차보호법 제7조 · 시행령 제8조(증액 한도 5%)",
        (
            "Rent can be raised by {pct}%",
            "While you live there, increases are capped at 5%. This sentence says {pct}%.",
            "Before signing, ask: when and on what basis is it {pct}%?",
        ),
        fn=_rent_increase,
    ),
    Rule(
        "lease.early_termination",
        "mid",
        "중간에 나가면 월세·중개보수를 계속 내도록 적혀 있어요",
        "계약 기간이 끝나기 전에 이사하면, 다음 사람이 들어올 때까지의 월세와 중개 수수료를 내가 내야 한다는 뜻이에요. 얼마가 될지 정해져 있지 않아요.",
        "중도 해지 때의 부담은 당사자가 정할 수 있지만, 기간과 금액의 끝이 적혀 있지 않으면 부담이 얼마나 커질지 알 수 없어요.",
        "서명 전에 물어보세요: 최대 몇 달치까지 제가 내나요? 중개보수는 얼마인가요?",
        "",
        (
            "Leaving early means you keep paying rent and the agent's fee",
            "If you move out before the term ends, you pay rent until someone else moves in, plus the agent's fee. No limit is written.",
            "Before signing, ask: what is the maximum I would pay? How much is the agent's fee?",
        ),
        pattern=r"(중도|만기\s*전|기간\s*중|계약기간\s*내).{0,24}(해지|퇴실|해약|이사).{0,70}(위약금|중개\s*(보수|수수료)|차임|월세|부담)",
    ),
    Rule(
        "lease.restore_broad",
        "mid",
        "나갈 때 도배·장판·청소비를 임차인이 내도록 적혀 있어요",
        "평범하게 살면서 생긴 벽지 변색이나 장판 닳음까지 내 돈으로 새로 해 주고 나가야 할 수 있어요.",
        "원상회복은 빌릴 때의 상태로 돌려놓는 것이고, 보통의 사용으로 생기는 낡음은 임차인 부담이 아니라는 것이 일반적인 해석이에요. 범위를 넓힌 특약은 금액이 다퉈질 수 있는 지점이에요.",
        "서명 전에 물어보세요: 입주 때 상태를 사진으로 남겨도 되나요? 얼마를, 어떤 경우에 내나요?",
        "민법 제615조 · 제654조(원상회복)",
        (
            "You pay for new wallpaper, flooring or cleaning when you leave",
            "You may have to pay to redo wallpaper or flooring that simply aged while you lived there.",
            "Before signing, ask: may I photograph the room now? How much, and in which cases, do I pay?",
        ),
        pattern=r"(퇴실|퇴거|명도|이사|계약\s*종료|만기).{0,24}(도배|장판|벽지|청소).{0,50}(임차인|세입자).{0,12}(부담|비용|납부)"
        r"|(도배|장판|벽지|입주\s*청소|퇴실\s*청소).{0,36}(임차인|세입자).{0,12}(부담|비용)"
        r"|원상\s*(복구|회복).{0,24}(일체|모든|전부).{0,24}(임차인|세입자)",
    ),
    Rule(
        "lease.liability_waiver",
        "mid",
        "임대인은 책임지지 않는다는 문장이 있어요",
        "물이 새거나 도둑이 들거나 불이 나도 집주인이 책임지지 않겠다는 내용이에요. 집 자체의 문제로 생긴 피해까지 내가 떠안을 수 있어요.",
        "건물의 하자에서 생긴 손해까지 한꺼번에 면책하는 문구는 어디까지 효력이 있는지 다퉈질 수 있어요. 무엇에 대한 책임인지 원문 그대로 확인하세요.",
        "서명 전에 물어보세요: 건물 문제(배관·누수) 때문에 생긴 피해도 포함인가요?",
        "민법 제623조(임대인의 의무)",
        (
            "The landlord takes no responsibility",
            "It says the landlord is not responsible for leaks, theft or fire — even damage caused by the building itself may fall on you.",
            "Before signing, ask: does this include damage from building problems such as pipes or leaks?",
        ),
        pattern=r"임대인은?.{0,60}(책임을?\s*지지\s*(않|아니)|책임이?\s*없|면책)",
    ),
    Rule(
        "lease.proxy",
        "mid",
        "임대인 본인이 아니라 대리인이 계약하는 것으로 보여요",
        "집주인 대신 다른 사람이 서명하는 계약이에요. 정말 집주인이 맡긴 것인지 서류로 확인해야 해요.",
        "대리 계약에서는 위임장과 인감증명서(또는 본인서명사실확인서)로 대리권을 확인하고, 가능하면 임대인 본인과 통화해 뜻을 확인하는 것이 일반적인 확인 절차예요.",
        "서명 전에 받아 두세요: 위임장, 인감증명서, 임대인 본인과의 통화 확인.",
        "민법 제114조(대리)",
        (
            "An agent, not the landlord, is signing",
            "Someone is signing in place of the owner. You need paper proof that the owner really authorised it.",
            "Before signing, get: a power of attorney, the owner's seal certificate, and a call with the owner.",
        ),
        pattern=r"대리인\s*[:：]?\s*(성명\s*[:：]?\s*)?[가-힣]{2,4}\s*(\(|서명|\(인\))|위임장|위임\s*받",
        confidence=0.6,
    ),
    Rule(
        "lease.maintenance",
        "low",
        "관리비 금액이 적혀 있지 않아요",
        "관리비를 낸다고만 하고 얼마인지, 무엇이 포함되는지 없어요. 월세 말고 매달 나가는 돈이 더 있을 수 있어요.",
        "관리비는 금액과 포함 항목(수도·인터넷·청소 등)을 계약서에 적어 두는 것이 권장돼요.",
        "서명 전에 물어보세요: 관리비는 한 달에 얼마이고 무엇이 들어 있나요?",
        "",
        (
            "The maintenance fee amount is missing",
            "It says you pay a maintenance fee but not how much or what it covers.",
            "Before signing, ask: how much per month, and what does it include?",
        ),
        fn=_maintenance,
        confidence=0.6,
    ),
    Rule(
        "lease.short_term",
        "info",
        "계약 기간이 2년보다 짧아요 (약 {months}개월)",
        "2년보다 짧게 정해도 세입자는 2년까지 살겠다고 할 수 있어요. 반대로 적힌 날에 나가는 것도 세입자가 고를 수 있어요.",
        "기간을 2년 미만으로 정한 주택 임대차는 2년으로 보되, 임차인은 2년 미만으로 정한 기간이 유효하다고 주장할 수 있어요.",
        "알아 두세요: 더 살고 싶으면 2년을 말할 수 있어요.",
        "주택임대차보호법 제4조",
        (
            "The term is shorter than two years (about {months} months)",
            "Even if a shorter term is written, a housing tenant may stay up to two years — or leave on the written date.",
            "Good to know: you may claim two years if you want to stay.",
        ),
        fn=_short_term,
        confidence=0.7,
    ),
    Rule(
        "lease.freeze_ok",
        "info",
        "잔금 전후로 새 근저당을 설정하지 않는다는 특약이 있어요",
        "잔금을 치른 직후에 집주인이 대출을 받아 내 보증금보다 앞서는 일을 막는 문장이에요. 세입자를 지켜 주는 내용이에요.",
        "전입신고의 효력은 다음 날 0시에 생기므로, 그 사이에 설정된 근저당이 앞설 수 있어요. 이 특약은 그 틈을 막기 위한 것이에요.",
        "잔금 날 등기부를 다시 떼어 실제로 지켜졌는지 확인하세요.",
        "주택임대차보호법 제3조(대항력은 다음 날부터)",
        (
            "Good sign: no new mortgage around the final payment",
            "This sentence stops the owner from taking a loan right after you pay, which would rank ahead of your deposit.",
            "On the final payment day, get a fresh registry copy to confirm.",
        ),
        pattern=_FREEZE,
        confidence=0.7,
    ),
    Rule(
        "lease.freeze_missing",
        "low",
        "잔금 다음 날까지 등기 상태를 유지한다는 특약이 보이지 않아요",
        "잔금을 낸 날 집주인이 대출을 받으면 그 대출이 내 보증금보다 먼저가 될 수 있는데, 이를 막는 문장을 찾지 못했어요. (문서의 일부만 넣었다면 다른 쪽에 있을 수 있어요)",
        "전입신고로 생기는 대항력은 다음 날 0시부터예요. 그래서 '잔금일 다음 날까지 새 권리를 설정하지 않는다'는 취지의 특약을 두는 경우가 많아요.",
        "서명 전에 물어보세요: 잔금 다음 날까지 근저당을 새로 잡지 않는다는 내용이 계약서 어디에 있나요?",
        "주택임대차보호법 제3조(대항력은 다음 날부터)",
        (
            "No clause freezing the registry until the day after final payment",
            "If the owner borrows on the day you pay, that loan can rank ahead of your deposit. We could not find a sentence preventing this (it may be on another page).",
            "Before signing, ask: where does the contract say no new mortgage until the day after final payment?",
        ),
        fn=_no_freeze,
        confidence=0.4,
    ),
    Rule(
        "lease.direct_deal",
        "info",
        "중개사 없이 직거래하는 계약으로 보여요",
        "공인중개사 이름이 보이지 않아요. 직거래에서는 등기부와 집주인 신분을 내가 직접 확인해야 해요. (문서의 일부만 넣었다면 무시하세요)",
        "중개사가 있으면 확인·설명 의무와 공제 보험이 있지만 직거래에는 없어요.",
        "계약 전에 직접 하세요: 등기부 떼기, 신분증과 등기부 소유자 대조.",
        "",
        (
            "This looks like a direct deal without an agent",
            "No licensed agent appears. In a direct deal you must check the registry and the owner's ID yourself.",
            "Before the contract: get the registry copy and match the owner's ID to it.",
        ),
        fn=_direct_deal,
        confidence=0.4,
    ),
)


# ====================================================================== 등기부등본
def _mortgages(ctx: Ctx) -> list[Hit]:
    cancelled = set(re.findall(r"(\d{1,2})번\s*근저당권\s*(?:설정)?\s*(?:등기)?\s*말소", ctx.text))
    found: list[tuple[T.Seg, int]] = []
    for seg in ctx.segs:
        if not re.search(r"근저당권\s*설정", seg.text) or re.search(r"말소", seg.text):
            continue
        rank = re.match(r"(?:순위번호\s*)?(\d{1,2})", seg.text)
        if rank and rank.group(1) in cancelled:
            continue
        amt = 0
        m = re.search(r"채권최고액", seg.text)
        if m:
            after = [a for a in T.find_amounts(seg.text) if a.start >= m.start()]
            amt = after[0].value if after else 0
        found.append((seg, amt))
    if not found:
        return []
    total = sum(a for _, a in found)
    key = re.search(r"채권최고액\s*금?\s*[\d,억천백만 ]+원|근저당권\s*설정", found[0][0].text)
    return [
        Hit(
            found[0][0],
            (key.start(), key.end()) if key else None,
            {"n": str(len(found)), "sum": T.fmt_krw(total) if total else "금액 확인 필요"},
            len(found) - 1,
        )
    ]


def _owner(ctx: Ctx) -> list[Hit]:
    last = None
    for seg in ctx.segs:
        if seg.section == "갑구" or "소유권" in seg.text:
            for m in re.finditer(rf"(?:소유자|공유자)\s*{_NAME}", seg.text):
                last = (seg, m)
    if not last:
        return []
    seg, m = last
    return [Hit(seg, (m.start(), m.end()), {"owner": m.group(1)})]


def _old_copy(ctx: Ctx) -> list[Hit]:
    for seg in ctx.segs:
        m = re.search(r"열람\s*일시|발행\s*일|발급\s*일", seg.text)
        if not m:
            continue
        ds = [h for h in T.find_dates(seg.text, ctx.today) if h.start >= m.start()]
        if ds:
            days = (ctx.today - ds[0].day).days
            if days > 7:
                return [Hit(seg, (ds[0].start, ds[0].end), {"days": str(days)})]
    return []


REGISTRY: tuple[Rule, ...] = (
    Rule(
        "registry.seizure",
        "high",
        "압류·가압류·경매 기록이 있어요",
        "이 집에 빚 때문에 법원이나 기관이 묶어 둔 기록이 있어요. 집이 경매로 넘어가면 보증금을 다 못 받을 수 있어요.",
        "압류·가압류·가처분·경매개시결정은 소유자의 채무 문제를 보여 주는 등기예요. 지워졌는지(말소)와 금액을 원문에서 확인하세요.",
        "계약 전에 물어보세요: 이 기록은 언제, 어떻게 없어지나요? 없어진 뒤 등기부를 다시 보여 주세요.",
        "민사집행법(압류·가압류)",
        (
            "There is a seizure or auction record",
            "A court or agency has tied up this property because of debt. If it is auctioned, you may not recover all of your deposit.",
            "Before the contract, ask: when and how will this record be removed? Show me the registry again afterwards.",
        ),
        pattern=r"가압류|압류|가처분|경매\s*개시\s*결정|임의경매|강제경매",
        confidence=0.75,
    ),
    Rule(
        "registry.trust",
        "high",
        "신탁된 부동산이에요",
        "집의 주인이 서류상 신탁회사로 되어 있어요. 신탁회사 동의 없이 예전 주인과 계약하면 보호받지 못할 수 있어요.",
        "신탁등기가 있으면 임대 권한이 누구에게 있는지는 신탁원부에 적혀 있어요. 등기소에서 신탁원부를 떼어 확인하는 것이 일반적인 절차예요.",
        "계약 전에 받아 두세요: 신탁원부, 신탁회사(수탁자)의 임대 동의서.",
        "신탁법 — 신탁원부로 임대 권한 확인",
        (
            "The property is held in trust",
            "On paper the owner is a trust company. A contract with the former owner without the trustee's consent may not protect you.",
            "Before the contract, get: the trust deed and the trustee's written consent to lease.",
        ),
        pattern=r"신탁|수탁자",
        confidence=0.7,
    ),
    Rule(
        "registry.lease_registration",
        "high",
        "임차권등기 기록이 있어요",
        "전에 살던 세입자가 보증금을 못 받아서 등기를 해 둔 흔적이에요. 같은 일이 나에게도 생길 수 있다는 신호예요.",
        "임차권등기명령은 보증금을 돌려받지 못한 임차인이 신청하는 등기예요. 지워졌는지와 금액을 확인하세요.",
        "계약 전에 물어보세요: 이전 세입자 보증금은 다 돌려주셨나요? 등기는 언제 지워지나요?",
        "주택임대차보호법 제3조의3(임차권등기명령)",
        (
            "A previous tenant registered a claim for an unpaid deposit",
            "This record means an earlier tenant did not get the deposit back. The same could happen to you.",
            "Before the contract, ask: was the previous tenant fully repaid? When will this record be removed?",
        ),
        pattern=r"임차권\s*등기|주택임차권|임차권\s*설정",
        confidence=0.75,
    ),
    Rule(
        "registry.provisional",
        "high",
        "가등기가 있어요",
        "나중에 다른 사람이 이 집의 주인이 될 수 있다고 미리 찍어 둔 기록이에요. 그렇게 되면 내 계약이 밀릴 수 있어요.",
        "가등기에 기한 본등기가 되면 그 사이의 권리가 뒤로 밀릴 수 있어요.",
        "계약 전에 물어보세요: 이 가등기는 무엇 때문이고 언제 지워지나요?",
        "부동산등기법(가등기)",
        (
            "There is a provisional registration",
            "Someone has reserved the right to become the owner later. If that happens, your contract may lose priority.",
            "Before the contract, ask: what is this for, and when will it be removed?",
        ),
        pattern=r"가등기",
        confidence=0.7,
    ),
    Rule(
        "registry.mortgage",
        "high",
        "이 집을 담보로 한 대출(근저당)이 {n}건 있어요 · 채권최고액 합계 {sum}",
        "집주인이 이 집을 맡기고 빌린 돈이 있어요. 집이 경매에 넘어가면 은행이 먼저 받아 가고, 남은 돈에서 내 보증금을 받아요.",
        "근저당의 채권최고액은 실제 빌린 돈보다 크게(보통 120~130%) 적혀요. 지워지지 않은 근저당의 채권최고액 합계와 내 보증금을 더한 금액이 집값에 비해 크면 보증금을 다 돌려받지 못할 수 있어요.",
        "계약 전에 물어보세요: 잔금 때 이 대출을 갚고 지워 주시나요? 계약서에 그렇게 적을 수 있나요?",
        "민법 제356조(저당권) · 주택임대차보호법 제3조의2(우선변제 순서)",
        (
            "There are {n} mortgage(s) on this home · maximum claim total {sum}",
            "The owner borrowed against this home. If it is auctioned, the bank is paid first and your deposit comes after.",
            "Before the contract, ask: will you repay and remove this loan at the final payment? Can we write that in the contract?",
        ),
        fn=_mortgages,
        confidence=0.75,
    ),
    Rule(
        "registry.jeonse_right",
        "mid",
        "전세권이 설정돼 있어요",
        "이미 다른 사람이 이 집에 전세 권리를 등기해 두었어요. 그 사람이 나보다 먼저예요.",
        "먼저 등기된 전세권은 뒤에 들어오는 임차인보다 앞서요. 지워졌는지와 금액을 확인하세요.",
        "계약 전에 물어보세요: 이 전세권은 언제 지워지나요?",
        "민법 제303조(전세권)",
        (
            "A registered jeonse right already exists",
            "Another person already registered a lease right on this home and ranks ahead of you.",
            "Before the contract, ask: when will it be removed?",
        ),
        pattern=r"전세권\s*설정",
        confidence=0.7,
    ),
    Rule(
        "registry.co_owners",
        "mid",
        "주인이 여러 명(공유)이에요",
        "집주인이 한 명이 아니에요. 지분이 절반을 넘는 사람들의 동의가 있어야 빌려줄 수 있어요.",
        "공유물의 관리(임대 포함)는 지분의 과반수로 정해요. 계약 상대가 과반 지분을 가졌는지, 나머지 공유자의 동의가 있는지 확인이 필요해요.",
        "계약 전에 확인하세요: 계약하는 사람의 지분, 다른 공유자의 동의서.",
        "민법 제265조(공유물의 관리)",
        (
            "The home has several owners",
            "There is more than one owner. Owners holding more than half must agree to lease it.",
            "Before the contract, check: the signer's share and the other owners' consent.",
        ),
        pattern=r"공유자|지분\s*\d+\s*분의\s*\d+",
        confidence=0.7,
    ),
    Rule(
        "registry.old_copy",
        "low",
        "등기부를 뗀 지 {days}일 지났어요",
        "등기부는 뗀 순간의 모습이에요. 그 뒤에 대출이나 압류가 새로 생겼을 수 있어요.",
        "계약하는 날과 잔금 치르는 날에 각각 새로 떼어 보는 것이 일반적인 확인 절차예요.",
        "계약 날·잔금 날에 인터넷등기소에서 다시 떼어 보세요.",
        "",
        (
            "This registry copy is {days} days old",
            "A registry copy shows only that moment. New loans or seizures may have been added since.",
            "Get a fresh copy on the contract day and on the final payment day.",
        ),
        fn=_old_copy,
        confidence=0.8,
    ),
    Rule(
        "registry.owner",
        "info",
        "등기부의 소유자는 {owner}님이에요 — 계약서의 임대인과 같은지 대조하세요",
        "집주인이라고 나온 사람과 등기부의 주인이 같은 사람인지 신분증으로 확인해야 해요.",
        "등기부 갑구의 마지막 소유자가 현재 소유자예요. 이름과 주민등록번호 앞자리를 신분증과 대조하세요.",
        "계약 날 확인하세요: 신분증의 이름·생년월일이 등기부와 같은지.",
        "",
        (
            "The registered owner is {owner} — match it with the landlord on your contract",
            "Check with an ID card that the person acting as landlord is the registered owner.",
            "On the contract day, check: does the name and birth date on the ID match the registry?",
        ),
        fn=_owner,
        confidence=0.6,
    ),
)

# ====================================================================== 세금 고지서·납부서
TAX: tuple[Rule, ...] = (
    Rule(
        "tax.collection",
        "high",
        "독촉·압류를 알리는 문장이 있어요",
        "이미 기한이 지났거나, 안 내면 재산을 묶겠다는 뜻이에요. 미루면 통장이나 매출이 막힐 수 있어요.",
        "독촉장을 받고도 내지 않으면 체납처분(압류)이 이어질 수 있어요. 한 번에 내기 어렵다면 세무서에 분납·납부기한 연장을 문의할 수 있어요.",
        "오늘 세무서(국세상담 126)에 물어보세요: 나눠 낼 수 있나요? 기한을 늦출 수 있나요?",
        "국세징수법(독촉·압류)",
        (
            "This mentions a demand notice or seizure",
            "The due date has passed, or your assets may be frozen if you do not pay.",
            "Call the tax office today and ask: can I pay in instalments or extend the due date?",
        ),
        pattern=r"독촉|체납처분|압류",
        expert=True,
    ),
    Rule(
        "tax.late_penalty",
        "mid",
        "기한을 넘기면 가산세가 붙어요",
        "납부기한 다음 날부터 하루하루 돈이 더 붙어요. 고지서를 받고도 기한까지 안 내면 한 번에 더 붙는 금액도 있어요.",
        "납부지연가산세는 안 낸 세금에 지난 날수만큼 붙고, 고지된 세금을 납부기한까지 내지 않으면 일정 비율이 따로 더해져요. 정확한 금액은 고지서·홈택스에서 확인하세요.",
        "납부기한을 원문 그대로 확인하고, 그 전에 내세요.",
        "국세기본법 제47조의4(납부지연가산세)",
        (
            "A late-payment penalty applies after the due date",
            "From the day after the due date, extra tax is added every day, plus a one-time addition if a billed tax is unpaid.",
            "Check the due date exactly as written and pay before it.",
        ),
        pattern=r"가산세|가산금|납부\s*지연",
    ),
    Rule(
        "tax.objection",
        "info",
        "금액이 잘못됐다고 생각하면 다툴 수 있는 기간이 적혀 있어요",
        "세금이 틀리게 나왔다고 생각하면 정해진 기간 안에 다시 봐 달라고 할 수 있어요. 기간이 지나면 못 해요.",
        "이의신청·심사청구·심판청구는 처분이 있음을 안 날(통지를 받은 날)부터 90일 이내에 해야 해요. 어떤 절차가 맞는지는 전문가와 상의하세요.",
        "고지서를 받은 날짜를 적어 두세요. 다툴 생각이면 세무사·국세상담(126)에 먼저 물어보세요.",
        "국세기본법 제61조 · 제66조 · 제68조",
        (
            "It states a period for disputing the amount",
            "If you think the tax is wrong, you can ask for a review within the stated period. After that you cannot.",
            "Write down the date you received this. If you plan to dispute, ask a tax professional first.",
        ),
        pattern=r"(이의신청|심사청구|심판청구|불복).{0,50}\d+\s*일|\d+\s*일\s*이내.{0,40}(이의신청|심사청구|심판청구)",
        expert=True,
    ),
    Rule(
        "tax.estimated",
        "info",
        "'예정' 고지·신고예요 — 미리 내는 세금이에요",
        "한 해(또는 반기)가 끝나기 전에 미리 내는 금액이에요. 나중에 확정신고 때 정산돼요.",
        "예정고지는 직전 과세기간에 낸 세금의 일정 비율을 미리 내도록 알리는 것으로, 확정신고 때 이미 낸 금액으로 빠져요.",
        "확정신고 때 이 금액이 빠졌는지 확인하세요.",
        "부가가치세법 제48조(예정신고와 납부) 등",
        (
            "This is a 'preliminary' bill — tax paid in advance",
            "You pay part of the tax before the period ends; it is settled at the final return.",
            "At the final return, check that this amount was deducted.",
        ),
        pattern=r"예정\s*(고지|신고|부과)",
        confidence=0.7,
    ),
    Rule(
        "tax.installment",
        "info",
        "나눠 낼 수 있다는 안내가 있어요",
        "한 번에 내기 어려우면 나눠 낼 수 있는 조건이 적혀 있어요.",
        "분납은 세목과 금액에 따라 조건이 달라요. 고지서의 조건을 원문 그대로 확인하세요.",
        "분납 조건(금액 기준·기한)을 원문에서 확인하세요.",
        "",
        (
            "Paying in instalments is mentioned",
            "If paying at once is hard, the conditions for instalments are written here.",
            "Check the instalment conditions exactly as written.",
        ),
        pattern=r"분납|분할\s*납부",
        confidence=0.7,
    ),
)


# ====================================================================== 공문 (소명·안내·통지)
def _disputed_amount(ctx: Ctx) -> list[Hit]:
    for seg in ctx.segs:
        m = re.search(r"차이|누락|과소|미신고|탈루|초과|부족", seg.text)
        amts = T.find_amounts(seg.text)
        if m and amts:
            return [Hit(seg, (amts[0].start, amts[0].end), {"amount": T.fmt_krw(amts[0].value)})]
    return []


LETTER: tuple[Rule, ...] = (
    Rule(
        "letter.no_reply",
        "high",
        "기한 안에 답하지 않으면 그대로 처분된다는 문장이 있어요",
        "답을 안 하거나 늦게 하면, 보낸 기관이 가지고 있는 자료대로 세금이나 과태료를 매길 수 있다는 뜻이에요.",
        "소명·해명 요청에 응하지 않으면 기관은 보유한 자료를 근거로 결정할 수 있어요. 어떤 자료로 어떻게 답할지는 전문가와 상의하는 것이 안전해요.",
        "기한 전에 정하세요: 누가(세무사·노무사) 답을 도와줄지, 어떤 자료를 낼지.",
        "",
        (
            "If you do not answer in time, the decision is made without you",
            "If you do not reply or reply late, the agency can charge tax or a fine based on the records it already has.",
            "Before the due date, decide: who will help you answer, and which documents to send.",
        ),
        pattern=r"(제출하지\s*(아니|않)|미제출|응하지\s*(아니|않)|회신(이|하지)?\s*(없|않|아니)|기한\s*(내|까지).{0,24}(않|아니)).{0,80}"
        r"(부과|결정|과세|처분|고지|불이익|직권|과태료|경정)",
        expert=True,
    ),
    Rule(
        "letter.penalty",
        "high",
        "과태료·추징 같은 불이익이 적혀 있어요",
        "돈을 더 내야 하거나 영업에 문제가 생길 수 있는 내용이에요.",
        "과태료·추징·영업정지는 사전통지와 의견 제출 기회가 주어지는 경우가 많아요. 의견을 낼 수 있는 기간과 방법을 원문에서 확인하세요.",
        "원문에서 찾으세요: 얼마인지, 의견을 낼 수 있는 기간과 방법.",
        "",
        (
            "It mentions a fine or additional charge",
            "You may have to pay more, or your business may be affected.",
            "Find in the letter: how much, and how and by when you may give your opinion.",
        ),
        pattern=r"과태료|추징|고발|영업\s*정지|직권\s*(말소|폐업)|가산세",
        expert=True,
    ),
    Rule(
        "letter.amount",
        "mid",
        "기관이 문제 삼는 금액은 {amount}이에요",
        "기관이 가진 자료와 내가 신고한 내용이 이만큼 다르다고 보고 있어요.",
        "차이가 생긴 이유(신고 누락, 자료 중복, 다른 사업장 매출 등)에 따라 답이 달라져요.",
        "장부와 통장에서 이 금액이 무엇인지 먼저 찾아보세요.",
        "",
        (
            "The amount in question is {amount}",
            "The agency believes its records and your filing differ by this amount.",
            "First find in your books and bank records what this amount is.",
        ),
        fn=_disputed_amount,
        confidence=0.7,
    ),
    Rule(
        "letter.attend",
        "mid",
        "출석·방문·현장 확인을 요구해요",
        "직접 가야 하거나 누군가 가게에 올 수 있어요. 날짜와 장소를 원문 그대로 확인하세요.",
        "출석 요구나 현장 확인에는 일시·장소·준비물이 적혀 있어요. 일정 변경이 가능한지는 담당자에게 물어야 해요.",
        "원문에서 찾으세요: 언제, 어디로, 무엇을 가지고.",
        "",
        (
            "It asks you to attend or announces a visit",
            "You must go in person, or someone may visit your shop. Check the date and place exactly as written.",
            "Find in the letter: when, where, and what to bring.",
        ),
        pattern=r"출석|방문\s*(요청|조사)|현장\s*(확인|조사)",
        confidence=0.7,
    ),
    Rule(
        "letter.discount",
        "info",
        "기한 안에 내면 줄여 주는 조건이 있어요",
        "정해진 기한 안에 스스로 내면 금액을 깎아 준다고 적혀 있어요. 다만 내고 나면 다투기 어려울 수 있어요.",
        "과태료는 의견 제출 기한 안에 자진 납부하면 감경받을 수 있어요. 납부하면 그 처분에 대한 절차가 끝나는 것으로 보는 경우가 있어, 다툴 생각이면 먼저 확인이 필요해요.",
        "얼마가 줄고 언제까지 내야 하는지 원문에서 확인하세요. 다툴 생각이면 내기 전에 물어보세요.",
        "질서위반행위규제법 제18조(자진납부자에 대한 과태료 감경)",
        (
            "There is a discount for paying within the period",
            "It says the amount is reduced if you pay voluntarily within the set period. After paying, disputing it may be hard.",
            "Check how much is reduced and by when. If you plan to dispute, ask before paying.",
        ),
        pattern=r"(자진|기한\s*(내|이내)|기간\s*(내|이내)).{0,30}(감경|경감|할인)|(감경|경감).{0,20}(자진|기한)",
        confidence=0.7,
    ),
    Rule(
        "letter.docs",
        "info",
        "내야 하는 서류가 나열돼 있어요 — '및'과 '또는'을 원문 그대로 보세요",
        "'및'은 둘 다, '또는'은 하나만 내면 된다는 뜻이에요. 쉼표 하나로 묶이는 범위가 달라지니 원문 그대로 확인하세요.",
        "나열에서 '및'·'또는'·쉼표가 어디에 걸리는지에 따라 내야 하는 서류의 수가 달라져요.",
        "서류를 하나씩 체크해 두세요. 헷갈리면 담당자에게 '전부인지 그중 하나인지' 물어보세요.",
        "",
        (
            "It lists the documents to send — read 'and' / 'or' exactly",
            "'및' means both, '또는' means either one. One comma can change what is grouped together.",
            "Tick the documents one by one. If unsure, ask the officer: all of them, or any one?",
        ),
        pattern=r"(제출\s*서류|제출\s*자료|구비\s*서류|첨부\s*서류|증빙\s*(서류|자료))\s*[:：]?.{4,}",
        confidence=0.8,
    ),
)


# ====================================================================== 근로계약서
def _wage(ctx: Ctx) -> tuple[T.Seg, str, int] | None:
    for seg in ctx.segs:
        m = re.search(r"(시급|시간급|월급|월\s*급여|기본급|임금)\s*[:：]?\s*", seg.text)
        if not m:
            continue
        amts = [a for a in T.find_amounts(seg.text) if a.start >= m.start()]
        if amts:
            kind = "hour" if re.search(r"시급|시간급", seg.text[m.start() : amts[0].start + 1]) else "month"
            return seg, kind, amts[0].value
    return None


def _min_wage(ctx: Ctx) -> list[Hit]:
    floor = MIN_WAGE.get(ctx.today.year)
    w = _wage(ctx)
    if not floor or not w:
        return []
    seg, kind, value = w
    if kind == "hour" and value < floor:
        return [
            Hit(seg, None, {"have": f"시급 {value:,}원", "floor": f"시급 {floor:,}원", "year": str(ctx.today.year)})
        ]
    if kind == "month" and 300_000 < value < floor * MONTHLY_HOURS:
        return [
            Hit(
                seg,
                None,
                {
                    "have": f"월 {value:,}원",
                    "floor": f"월 {floor * MONTHLY_HOURS:,}원(주 40시간 기준)",
                    "year": str(ctx.today.year),
                },
            )
        ]
    return []


def _probation(ctx: Ctx) -> list[Hit]:
    for seg in ctx.segs:
        if "수습" not in seg.text:
            continue
        m = re.search(r"(\d{2,3})\s*(?:%|퍼센트)", seg.text)
        if m and int(m.group(1)) < 90:
            return [Hit(seg, (m.start(), m.end()), {"pct": m.group(1)})]
        mm = re.search(r"수습.{0,12}?(\d{1,2})\s*개월", seg.text)
        if mm and int(mm.group(1)) > 3 and re.search(r"감액|%|퍼센트|최저임금", seg.text):
            return [Hit(seg, (mm.start(), mm.end()), {"pct": "90 미만"})]
    return []


def _weekly_hours(ctx: Ctx) -> list[Hit]:
    for seg in ctx.segs:
        m = re.search(r"주\s*(\d{2})\s*시간", seg.text)
        if m and int(m.group(1)) > 52:
            return [Hit(seg, (m.start(), m.end()), {"hours": m.group(1)})]
        t = re.search(
            r"(\d{1,2})\s*시\s*(?:(\d{1,2})\s*분)?\s*(?:부터|~|-)\s*(\d{1,2})\s*시\s*(?:(\d{1,2})\s*분)?", seg.text
        )
        d = re.search(r"주\s*(\d)\s*일", seg.text)
        if t and d:
            start = int(t.group(1)) + int(t.group(2) or 0) / 60
            end = int(t.group(3)) + int(t.group(4) or 0) / 60
            span = end - start if end > start else end + 24 - start
            daily = span - (1 if span >= 8 else 0.5 if span >= 4 else 0)  # 법정 최소 휴게를 뺀 시간
            weekly = daily * int(d.group(1))
            if weekly > 52:
                return [Hit(seg, (t.start(), t.end()), {"hours": f"{weekly:g}"})]
    return []


_REQUIRED = (
    ("휴게시간", r"휴게"),
    ("휴일(주휴일)", r"휴일|주휴"),
    ("연차유급휴가", r"연차|유급\s*휴가"),
    ("임금 지급일·방법", r"지급일|지급\s*방법|임금\s*지급"),
    ("근무 장소", r"근무\s*장소|취업\s*장소|근무지"),
    ("업무 내용", r"업무(의)?\s*내용|담당\s*업무|종사\s*업무"),
)


def _missing_required(ctx: Ctx) -> list[Hit]:
    if len(ctx.text) < 150:
        return []
    missing = [name for name, rx in _REQUIRED if not re.search(rx, ctx.text)]
    return [Hit(None, None, {"items": " · ".join(missing), "n": str(len(missing))})] if missing else []


LABOR: tuple[Rule, ...] = (
    Rule(
        "labor.penalty_clause",
        "high",
        "그만두면 돈을 물어내도록 미리 정해 두었어요",
        "일찍 그만두면 정해진 돈을 내야 한다는 문장이에요. 법은 이렇게 미리 금액을 정해 두는 것을 금지해요.",
        "사용자는 근로계약을 지키지 못한 경우의 위약금이나 손해배상액을 미리 정하는 계약을 맺지 못해요. 교육비 반환 약정은 조건에 따라 달리 볼 수 있어 전문가 확인이 필요해요.",
        "이 문장은 노무사·고용노동부(1350)에 확인하세요.",
        "근로기준법 제20조(위약 예정의 금지)",
        (
            "A fixed payment is set if the worker quits",
            "It says a set amount must be paid for quitting early. The law bans fixing such amounts in advance.",
            "Check this sentence with a labour attorney or the Ministry of Employment and Labor (1350).",
        ),
        pattern=r"(퇴사|퇴직|사직|이직|그만).{0,50}(위약금|배상|변상|반환한다|반환하여야|물어)|(위약금|손해배상액).{0,24}(금\s*)?[\d,]+\s*(만\s*)?원",
        expert=True,
    ),
    Rule(
        "labor.min_wage",
        "high",
        "적힌 임금({have})이 {year}년 최저임금({floor})보다 적어 보여요",
        "나라에서 정한 가장 낮은 임금보다 적게 적혀 있어요. 일하는 시간이 주 40시간보다 짧으면 괜찮을 수 있어요.",
        "최저임금보다 적게 정한 임금 부분은 효력이 없고 최저임금액을 줘야 해요. 월급은 실제 근로시간으로 나눠 시급을 계산해야 정확해요.",
        "실제 일하는 시간으로 시급을 계산해 보세요. 헷갈리면 고용노동부(1350)에 물어보세요.",
        "최저임금법 제6조",
        (
            "The written wage ({have}) looks below the {year} minimum wage ({floor})",
            "The wage is lower than the legal minimum. It may be fine if weekly hours are fewer than 40.",
            "Work out the hourly rate from actual hours. If unsure, call 1350.",
        ),
        fn=_min_wage,
        confidence=0.6,
    ),
    Rule(
        "labor.probation_pay",
        "mid",
        "수습 기간에 임금을 {pct}%로 낮춘다고 적혀 있어요",
        "수습 때 덜 주는 것은 최저임금의 90%까지만, 그것도 길어야 3개월까지만 돼요.",
        "수습 감액은 1년 이상 근로계약을 맺고 수습 3개월 이내인 경우에만 최저임금의 90%까지 가능하고, 단순노무 직종에는 적용되지 않아요. 낮춘 금액이 그 선보다 적으면 문제가 돼요.",
        "낮춘 금액을 시급으로 계산해 최저임금의 90%보다 많은지 확인하세요.",
        "최저임금법 제5조 제2항",
        (
            "Pay is cut to {pct}% during probation",
            "Probation pay may go down only to 90% of the minimum wage, and for three months at most.",
            "Work out the reduced hourly pay and check that it is above 90% of the minimum wage.",
        ),
        fn=_probation,
        confidence=0.6,
    ),
    Rule(
        "labor.weekly_hours",
        "high",
        "근로시간이 주 {hours}시간으로 계산돼요 (한도 52시간)",
        "일주일에 일할 수 있는 시간은 기본 40시간에 연장 12시간을 더한 52시간까지예요. 적힌 시간대로면 이를 넘어요.",
        "법정 근로시간은 주 40시간이고 연장근로는 주 12시간까지예요. 5인 미만 사업장은 근로시간 규정 일부가 적용되지 않아 사업장 규모를 확인해야 해요.",
        "휴게시간을 빼고 실제 일하는 시간을 다시 세어 보세요. 사업장 인원(5인 이상인지)도 확인하세요.",
        "근로기준법 제50조 · 제53조",
        (
            "Working time comes to {hours} hours a week (limit 52)",
            "The weekly limit is 40 hours plus 12 overtime hours. The written schedule goes over it.",
            "Recount actual hours without breaks, and check whether the workplace has five or more workers.",
        ),
        fn=_weekly_hours,
        confidence=0.55,
    ),
    Rule(
        "labor.inclusive_wage",
        "mid",
        "수당이 급여에 '포함'된다고만 적혀 있어요",
        "연장·야간·휴일에 일한 값이 월급에 다 들어 있다고 하면서, 얼마가 기본급이고 얼마가 수당인지 나눠 적지 않았어요.",
        "임금의 구성 항목과 계산 방법은 글로 밝혀야 해요. 항목과 금액이 나뉘어 있지 않으면 실제 일한 시간에 비해 덜 받았는지 따질 수 없어요.",
        "물어보세요: 기본급은 얼마, 연장·야간·휴일수당은 각각 얼마(몇 시간분)인가요?",
        "근로기준법 제17조 · 제56조",
        (
            "Allowances are only said to be 'included' in the wage",
            "Overtime, night and holiday pay are said to be inside the monthly wage, without saying how much is base pay and how much is each allowance.",
            "Ask: how much is base pay, and how much (for how many hours) is each allowance?",
        ),
        pattern=r"포괄\s*임금|(제\s*수당|각종\s*수당|연장.{0,16}수당|수당\s*등?).{0,24}(포함한다|포함하여|포함된|포함함|포함)",
    ),
    Rule(
        "labor.wage_deduction",
        "mid",
        "임금에서 돈을 뗀다는 문장이 있어요",
        "지각·실수·손해를 이유로 월급에서 빼겠다는 내용이에요. 임금은 전부 줘야 하는 것이 원칙이에요.",
        "임금은 통화로 직접 전액을 지급해야 하고, 감급 제재에도 한도가 있어요.",
        "물어보세요: 어떤 경우에 얼마까지 빼나요? 근거가 무엇인가요?",
        "근로기준법 제43조 · 제95조",
        (
            "Money may be taken out of the wage",
            "It says pay can be cut for lateness, mistakes or damage. Wages must normally be paid in full.",
            "Ask: in which cases, and up to how much?",
        ),
        pattern=r"(임금|급여|월급).{0,24}(공제|상계|차감).{0,36}(손해|변상|벌금|지각|결근|파손)|(벌금|벌칙금).{0,24}(공제|차감)",
    ),
    Rule(
        "labor.noncompete",
        "mid",
        "그만둔 뒤 같은 업종에서 일하지 못하게 해요",
        "퇴사한 뒤에도 비슷한 일을 못 하게 막는 문장이에요. 기간과 지역이 넓으면 지나친 제한일 수 있어요.",
        "경업금지 약정은 보호할 이익, 기간·지역·직종, 대가 유무 등에 따라 효력이 달라져요.",
        "물어보세요: 기간과 범위는 어디까지인가요? 대가가 있나요?",
        "",
        (
            "It restricts working in the same field after leaving",
            "It blocks similar work even after you quit. A long period or wide area may be excessive.",
            "Ask: how long and how wide? Is anything paid for it?",
        ),
        pattern=r"경업\s*금지|동종\s*(업계|업종).{0,24}(취업|창업|종사).{0,12}(금지|할 수 없|하지\s*(않|아니))",
        confidence=0.6,
    ),
    Rule(
        "labor.missing_required",
        "mid",
        "꼭 적어야 하는 내용 중 {n}가지가 보이지 않아요: {items}",
        "근로계약서에는 임금, 일하는 시간, 쉬는 날, 연차휴가 등을 글로 적어야 해요. 이 문서에서는 찾지 못했어요. (문서의 일부만 넣었다면 다른 쪽에 있을 수 있어요)",
        "임금의 구성항목·계산방법·지급방법, 소정근로시간, 휴일, 연차 유급휴가는 서면으로 명시해 근로자에게 줘야 하는 사항이에요.",
        "계약서에 이 항목들이 어디 있는지 다시 찾아보세요.",
        "근로기준법 제17조(근로조건의 명시)",
        (
            "{n} required item(s) were not found: {items}",
            "An employment contract must state wages, working hours, days off and annual leave in writing. We could not find these here (they may be on another page).",
            "Look again for where these items are written.",
        ),
        fn=_missing_required,
        confidence=0.5,
    ),
)


# ====================================================================== 지원사업 공고
def _exclusions(ctx: Ctx) -> list[Hit]:
    for seg in ctx.segs:
        m = re.search(r"제외\s*대상|지원\s*제외|신청\s*제외|신청\s*불가", seg.text)
        if m:
            body = seg.text[m.end() :]
            n = len([p for p in re.split(r"[,;]", body) if len(p.strip()) >= 3])  # 쉼표로 나뉜 항목 수
            return [Hit(seg, (m.start(), m.end()), {"n": str(max(n, 1))})]
    return []


def _numeric_eligibility(ctx: Ctx) -> list[Hit]:
    for seg in ctx.segs:
        if re.search(r"지원\s*대상|신청\s*자격|자격\s*요건|신청\s*대상", seg.text):
            m = re.search(r"\d[\d,]*\s*(억\s*원|만\s*원|원|인|명|년|개월|세|%)\s*(이상|이하|미만|초과|이내)", seg.text)
            if m:
                n = len(re.findall(r"이상|이하|미만|초과|이내", seg.text))
                return [Hit(seg, (m.start(), m.end()), {"n": str(n)})]
    return []


GRANT: tuple[Rule, ...] = (
    Rule(
        "grant.exclusions",
        "mid",
        "제외 대상이 {n}가지 적혀 있어요 — 하나라도 해당하면 신청해도 떨어져요",
        "조건이 맞아도 여기 적힌 것 중 하나라도 해당하면 받을 수 없어요. '또는'으로 이어진 것은 하나만 해당해도 제외예요.",
        "제외 요건은 나열의 접속어('또는'·'및')와 쉼표에 따라 범위가 달라져요. 원문 그대로 하나씩 대조하세요.",
        "하나씩 확인하세요: 세금 체납, 예전에 받은 지원, 업종, 휴·폐업 여부.",
        "",
        (
            "{n} exclusion condition(s) are listed — any one of them disqualifies you",
            "Even if you qualify, you cannot receive support if any item here applies. Items joined by 'or' each disqualify on their own.",
            "Check one by one: unpaid taxes, earlier support, business type, closure.",
        ),
        fn=_exclusions,
    ),
    Rule(
        "grant.numeric",
        "mid",
        "숫자 조건이 {n}개 있어요 — '이상·이하·미만'을 원문 그대로 보세요",
        "'5인 미만'은 5명이면 안 되고, '5인 이하'는 5명도 돼요. 한 글자 차이로 대상이 갈려요.",
        "'미만·초과'는 그 숫자를 포함하지 않고 '이상·이하'는 포함해요. 기준 시점(공고일·직전 연도)도 함께 확인하세요.",
        "내 숫자(직원 수·매출·영업 기간)를 기준 시점에 맞춰 대조하세요.",
        "",
        (
            "There are {n} numeric conditions — read 'or more / or less / under' exactly",
            "'5인 미만' excludes exactly 5; '5인 이하' includes 5. One word decides whether you qualify.",
            "Match your own numbers (staff, sales, months in business) at the stated reference date.",
        ),
        fn=_numeric_eligibility,
    ),
    Rule(
        "grant.first_come",
        "mid",
        "예산이 떨어지면 마감일 전에 끝날 수 있어요",
        "적힌 마감일까지 기다리면 늦을 수 있어요. 먼저 낸 사람부터 받는 방식이에요.",
        "선착순·예산 소진 시 조기 마감 조건이 있으면 실제 마감은 공고의 마감일보다 빠를 수 있어요.",
        "접수 시작일에 맞춰 준비하세요.",
        "",
        (
            "It may close before the deadline when the budget runs out",
            "Waiting until the written deadline may be too late — it is first come, first served.",
            "Prepare to apply on the opening day.",
        ),
        pattern=r"선착순|예산\s*소진|조기\s*마감",
    ),
    Rule(
        "grant.clawback",
        "mid",
        "받은 돈을 돌려줘야 하는 조건이 있어요",
        "받은 뒤 일정 기간 안에 가게를 닫거나 옮기면 지원금을 다시 내야 할 수 있어요.",
        "환수 조건의 기간('○년 이내')과 사유를 원문 그대로 확인하세요.",
        "확인하세요: 몇 년 안에, 어떤 경우에 돌려줘야 하나요?",
        "",
        (
            "There are conditions for paying the money back",
            "If you close or move within a set period after receiving it, you may have to return the money.",
            "Check: within how many years, and in which cases?",
        ),
        pattern=r"환수|반납|반환하여야",
    ),
    Rule(
        "grant.self_pay",
        "low",
        "내가 내야 하는 몫(자부담·부가세)이 있어요",
        "지원금이 전부를 대 주지 않아요. 부가세나 일정 비율은 내 돈으로 내야 해요.",
        "지원 비율·한도와 부가가치세 제외 여부에 따라 실제 받는 금액이 달라져요.",
        "견적서 금액에서 실제로 내가 낼 돈을 계산해 보세요.",
        "",
        (
            "Part of the cost is yours (self-payment or VAT)",
            "The grant does not cover everything; VAT or a share is paid by you.",
            "From the quote, work out what you will actually pay.",
        ),
        pattern=r"자부담|부가(가치)?세\s*(는|은)?\s*제외|본인\s*부담",
        confidence=0.7,
    ),
    Rule(
        "grant.docs",
        "info",
        "내야 하는 서류가 나열돼 있어요 — '및'과 '또는'을 원문 그대로 보세요",
        "'및'은 둘 다, '또는'은 하나만 내면 된다는 뜻이에요. 쉼표 하나로 묶이는 범위가 달라지니 원문 그대로 확인하세요.",
        "나열에서 '및'·'또는'·쉼표가 어디에 걸리는지에 따라 내야 하는 서류의 수가 달라져요.",
        "서류를 하나씩 체크해 두세요.",
        "",
        (
            "It lists the documents to send — read 'and' / 'or' exactly",
            "'및' means both, '또는' means either one. One comma can change what is grouped together.",
            "Tick the documents one by one.",
        ),
        pattern=r"(제출\s*서류|구비\s*서류|첨부\s*서류|신청\s*서류)\s*[:：]?.{4,}",
    ),
)

# ====================================================================== 요금·과태료 고지서 / 기타
BILL: tuple[Rule, ...] = (
    Rule(
        "bill.cutoff",
        "high",
        "안 내면 끊기거나 압류된다는 문장이 있어요",
        "기한을 넘기면 전기·수도·서비스가 끊기거나 재산이 묶일 수 있어요.",
        "공급 중단·이용 정지·압류 예고에는 날짜가 적혀 있어요. 원문 그대로 확인하세요.",
        "언제부터인지 원문에서 날짜를 찾으세요.",
        "",
        (
            "Service may be cut off or assets seized if unpaid",
            "After the due date, electricity, water or the service may stop, or assets may be frozen.",
            "Find the date in the original text.",
        ),
        pattern=r"단전|단수|공급\s*중단|이용\s*정지|압류",
    ),
    Rule(
        "bill.late_fee",
        "mid",
        "기한을 넘기면 연체료가 붙어요",
        "납부기한이 지나면 돈이 더 붙어요.",
        "연체료·가산금의 비율과 계산 방법은 고지서에 적혀 있어요.",
        "납부기한을 원문 그대로 확인하세요.",
        "",
        (
            "A late fee applies after the due date",
            "Extra money is added once the due date passes.",
            "Check the due date exactly as written.",
        ),
        pattern=r"연체료|가산금|연체\s*이자",
    ),
)
GENERIC: tuple[Rule, ...] = (
    Rule(
        "gen.penalty",
        "low",
        "돈을 물어야 하는 조건이 적혀 있어요",
        "약속을 못 지키면 돈을 내야 한다는 문장이에요. 얼마인지, 어떤 경우인지 원문 그대로 확인하세요.",
        "위약금·손해배상·지체상금은 금액과 발생 조건을 원문에서 확인해야 해요.",
        "얼마를, 어떤 경우에 내는지 원문에서 찾으세요.",
        "",
        (
            "A payment is due if a condition is not met",
            "It says you pay money if a promise is not kept. Check how much and in which cases.",
            "Find in the text how much and in which cases.",
        ),
        pattern=r"위약금|손해배상|지체상금|과태료",
        confidence=0.5,
    ),
    Rule(
        "gen.auto_renew",
        "low",
        "가만히 두면 자동으로 연장·결제돼요",
        "따로 말하지 않으면 계약이 이어지거나 돈이 빠져나가요.",
        "자동 연장·갱신·결제에는 그만두려면 언제까지 알려야 하는지가 함께 적혀 있어요.",
        "그만두려면 언제까지 알려야 하는지 찾으세요.",
        "",
        (
            "It renews or charges automatically",
            "Unless you say otherwise, the contract continues or money is taken.",
            "Find by when you must give notice to stop.",
        ),
        pattern=r"자동\s*(연장|갱신|결제)",
        confidence=0.6,
    ),
)

RULES: dict[str, tuple[Rule, ...]] = {
    "lease": LEASE,
    "registry": REGISTRY,
    "tax_notice": TAX,
    "official_letter": LETTER,
    "labor_contract": LABOR,
    "grant_notice": GRANT,
    "bill": BILL,
    "unknown": GENERIC,
}
BY_CODE: dict[str, Rule] = {r.code: r for rs in RULES.values() for r in rs}
SEVERITY_ORDER = {"high": 0, "mid": 1, "low": 2, "info": 3}


def run(ctx: Ctx) -> list[tuple[Rule, Hit]]:
    out: list[tuple[Rule, Hit]] = []
    for rule in RULES.get(ctx.doc_type, GENERIC):
        hits = rule.fn(ctx) if rule.fn else _search(ctx, rule.pattern)
        if hits:
            out.append((rule, hits[0]))
    codes = {r.code for r, _ in out}
    if "lease.freeze_ok" in codes:  # 안전장치가 있으면 '없어요' 신호는 내지 않는다
        out = [(r, h) for r, h in out if r.code != "lease.freeze_missing"]
    return sorted(out, key=lambda x: SEVERITY_ORDER[x[0].severity])
