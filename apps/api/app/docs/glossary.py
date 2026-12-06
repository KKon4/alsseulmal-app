"""서류 용어 사전 ('용어' 탭, ADR-016): 넣은 서류에 나온 어려운 말을 찾아 쉬운 말로 풀어 준다.

- 뜻풀이는 사람이 쓴 문안이다. LLM을 부르지 않고, 사전에 없는 말의 뜻은 지어내지 않는다.
- 하는 일은 '이 말은 이런 뜻이에요 · 서류에서 이것을 확인하세요'까지. 유불리 판단이나 고쳐 쓸 문구는 만들지 않는다.
- 근거(basis)는 전문가 검수 전이다 — 화면이 그렇게 표시한다. 기간·비율 같은 숫자는 법이 바뀌면 달라질 수 있다.
- 찾는 패턴은 파이썬 re 와 브라우저 정규식이 똑같이 읽는 문법만 쓴다(lookbehind·\\b·\\w·\\s 금지, 띄어쓰기는 ' ?').
  HTML 한 장짜리 프로토타입(prototype/build_v3.py)이 이 표를 그대로 가져다 쓴다.
- 한 낱말이 문서 종류에 따라 뜻이 달라지면(계약기간·정산·인도 …) docs 로 문서 종류를 묶는다.
"""

import re
from dataclasses import dataclass

from app.docs import text as T

# 분야 (용어 탭의 거르기 칩) — (코드, 이름, 영어 이름)
DOMAINS: tuple[tuple[str, str, str], ...] = (
    ("lease", "임대차", "Lease"),
    ("registry", "등기부", "Property register"),
    ("tax", "세금", "Tax"),
    ("labor", "근로", "Employment"),
    ("grant", "지원사업", "Grants"),
    ("bill", "요금·과태료", "Bills & fines"),
    ("common", "공통", "General"),
)
DOMAIN_LABEL = {c: label for c, label, _ in DOMAINS}
DOMAIN_EN = {c: en for c, _, en in DOMAINS}


@dataclass(frozen=True)
class Term:
    code: str
    term: str  # 표제어
    domain: str
    pattern: str  # 서류에서 찾는 정규식
    easy: str  # 쉬운 뜻
    detail: str = ""  # '자세히' 수준에서 덧붙이는 설명
    check: str = ""  # 서류에서 확인할 것 — 고쳐 쓸 문구가 아니다
    basis: str = ""  # 근거 법령·관행 (검수 전)
    aliases: tuple[str, ...] = ()  # 찾기에서 함께 걸리는 다른 이름
    en: tuple[str, str] = ("", "")  # (English name, plain explanation)
    docs: tuple[str, ...] = ()  # 이 문서 종류에서만 찾는다 (비우면 어디서나)


@dataclass(frozen=True)
class Hit:
    term: Term
    count: int  # 서류에 나온 횟수
    start: int  # 처음 나온 자리 (정규화한 원문 기준)
    end: int
    seg: T.Seg | None  # 처음 나온 문장
    marks: tuple[tuple[int, int], ...]  # 그 문장 안에서 이 말이 나온 자리들
    spans: tuple[tuple[int, int], ...]  # 서류 전체에서 이 말이 나온 자리들 (원문 기준)


_L = ("lease",)
_G = ("grant_notice",)
_W = ("labor_contract",)

TERMS: tuple[Term, ...] = (
    # ================================================================== 임대차
    Term(
        "lease.lessor",
        "임대인",
        "lease",
        r"임대인",
        "집을 빌려주는 사람, 곧 집주인이에요.",
        "계약서의 임대인이 등기부등본의 소유자와 같은 사람인지가 가장 먼저 볼 곳이에요. "
        "다르면 대신 계약할 권한이 있는지(위임장·인감증명서)를 확인해야 해요.",
        "임대인의 이름이 등기부등본 갑구의 소유자와 같은가요?",
        "민법 제618조(임대차의 의의)",
        ("집주인", "건물주"),
        (
            "Landlord (lessor)",
            "The person who rents the home out. Check that this name matches the owner on the property register.",
        ),
    ),
    Term(
        "lease.lessee",
        "임차인",
        "lease",
        r"임차인",
        "집을 빌려 쓰는 사람, 곧 세입자예요.",
        "계약서에 임차인으로 이름이 적힌 사람이 보증금을 돌려받을 권리를 가져요.",
        "",
        "민법 제618조(임대차의 의의)",
        ("세입자",),
        ("Tenant (lessee)", "The person who rents and lives in the home."),
    ),
    Term(
        "lease.deposit",
        "보증금",
        "lease",
        r"보증금|전세금",
        "계약이 끝나고 집을 비워 줄 때 돌려받기로 하고 집주인에게 맡기는 돈이에요.",
        "밀린 월세나 고칠 비용이 있으면 그만큼 빼고 돌려받을 수 있어요. "
        "금액이 크니 누구 계좌로 보내는지, 언제 돌려받는지를 원문에서 확인하세요.",
        "보증금을 보내는 계좌의 예금주가 임대인 본인인가요? 돌려받는 날이 적혀 있나요?",
        "민법 제618조 · 주택임대차보호법 제3조의2",
        ("전세금", "임대차보증금"),
        (
            "Security deposit",
            "Money you hand to the landlord and get back when you move out. "
            "Unpaid rent or repair costs may be deducted.",
        ),
    ),
    Term(
        "lease.rent",
        "차임",
        "lease",
        r"차임|월세|임대료",
        "집을 빌려 쓰는 값으로 다달이 내는 돈, 곧 월세예요.",
        "언제(매월 며칠), 어디로(계좌) 내는지와 밀렸을 때 어떻게 되는지를 함께 보세요. "
        "주택은 밀린 금액이 두 달치에 이르면 집주인이 계약을 끝낼 수 있어요.",
        "",
        "민법 제618조 · 제640조(차임 연체와 해지)",
        ("월세", "임대료", "월차임"),
        (
            "Rent",
            "The monthly payment for using the home. For housing, the landlord may end the contract "
            "once unpaid rent reaches two months' worth.",
        ),
    ),
    Term(
        "lease.down_payment",
        "계약금",
        "lease",
        r"계약금",
        "계약하는 날 먼저 내는 돈이에요. 보통 보증금의 10% 안팎이에요.",
        "잔금을 치르기 전(약속한 일을 실제로 시작하기 전)까지는, 낸 사람은 계약금을 포기하고 "
        "받은 사람은 두 배를 돌려주고 계약을 없던 일로 할 수 있어요.",
        "계약을 깨면 계약금이 어떻게 되는지 적혀 있나요?",
        "민법 제565조(해약금)",
        ("해약금",),
        (
            "Down payment",
            "Money paid on the day of signing. Until performance starts, the payer can walk away by "
            "giving it up, and the receiver by returning double.",
        ),
    ),
    Term(
        "lease.interim",
        "중도금",
        "lease",
        r"중도금",
        "계약금과 잔금 사이에 내는 돈이에요.",
        "중도금을 내면 약속한 일을 시작한 것으로 보아, 그 뒤에는 계약금만 포기하고 계약을 깨기가 어려워져요.",
        "",
        "민법 제565조(해약금)",
        (),
        (
            "Interim payment",
            "A payment between the down payment and the balance. Once it is paid, the contract can no "
            "longer be cancelled just by forfeiting the down payment.",
        ),
    ),
    Term(
        "lease.balance",
        "잔금",
        "lease",
        r"잔금",
        "계약금(과 중도금)을 뺀 나머지 돈이에요. 보통 이사 들어가는 날 내요.",
        "잔금을 내는 날이 집을 넘겨받는 날이고, 전입신고와 확정일자도 이날에 맞춰요. "
        "잔금을 내기 직전에 등기부등본을 한 번 더 떼어 새 근저당이 생기지 않았는지 보는 것이 좋아요.",
        "잔금일과 입주일이 같은 날인가요? 잔금 날 등기부등본을 다시 확인했나요?",
        "",
        (),
        (
            "Balance payment",
            "The rest of the money after the down payment, usually paid on move-in day. "
            "Re-check the property register right before paying.",
        ),
    ),
    Term(
        "lease.special",
        "특약",
        "lease",
        r"특약",
        "인쇄된 표준 문구 말고, 두 사람이 따로 정한 약속이에요.",
        "특약은 일반 조항보다 먼저 적용되는 일이 많고, 세입자에게 불리한 내용이 숨어 있기 쉬운 곳이에요. "
        "한 줄씩 원문 그대로 읽어 보세요. 법보다 세입자에게 불리한 특약 가운데에는 효력이 없는 것도 있어요.",
        "특약을 한 줄씩 읽었나요? 뜻이 분명하지 않은 줄은 서명 전에 물어보세요.",
        "주택임대차보호법 제10조(임차인에게 불리한 약정)",
        ("특약사항",),
        (
            "Special terms",
            "Extra promises the parties add to the standard form. They often override the printed clauses "
            "and are where unfavourable terms hide — read each line.",
        ),
    ),
    Term(
        "lease.term",
        "임대차기간",
        "lease",
        r"임대차 ?기간|계약 ?기간",
        "집을 빌려 쓰기로 한, 시작하는 날부터 끝나는 날까지의 기간이에요.",
        "주택은 기간을 2년보다 짧게 정했더라도 세입자가 2년까지 살겠다고 주장할 수 있어요. "
        "끝나는 날이 갱신·해지를 알리는 기한의 기준이 되니 정확한 날짜를 확인하세요.",
        "시작일과 끝나는 날이 원문에 어떻게 적혀 있나요?",
        "주택임대차보호법 제4조",
        ("계약기간",),
        (
            "Lease term",
            "The period from start date to end date. For housing, a tenant may claim two years even if "
            "a shorter term is written.",
        ),
        _L,
    ),
    Term(
        "lease.delivery",
        "인도",
        "lease",
        r"인도(?=일|받|하|한|를|와|로부터|에 )",
        "집을 실제로 넘겨주고 넘겨받는 것, 곧 열쇠를 받고 들어가 살 수 있게 되는 것이에요.",
        "인도받은 날(입주일)이 여러 기한의 기준이 돼요. "
        "집주인이 바뀌어도 버틸 수 있는 힘(대항력)도 인도와 전입신고를 모두 마쳐야 생겨요.",
        "",
        "주택임대차보호법 제3조 제1항",
        ("명도", "입주"),
        ("Handover (delivery)", "Actually handing over the home — getting the keys. Several deadlines count from it."),
        _L,
    ),
    Term(
        "lease.move_in_report",
        "전입신고",
        "lease",
        r"전입 ?신고",
        "이사한 집으로 주소를 옮겼다고 주민센터에 알리는 일이에요. 이사한 날부터 14일 안에 해야 해요.",
        "집을 넘겨받고 전입신고를 마치면 그다음 날부터, 집주인이 바뀌어도 계속 살 수 있는 힘(대항력)이 생겨요. "
        "그래서 이사하는 날 바로 하는 것이 안전해요. 주민센터나 정부24에서 할 수 있어요.",
        "이사하는 날 전입신고를 할 수 있나요? 계약서의 주소(동·호수)가 실제 집과 같은가요?",
        "주민등록법 제16조 · 주택임대차보호법 제3조",
        ("주소 이전", "주민등록"),
        (
            "Move-in report",
            "Telling the community centre that you moved, within 14 days. Once you have the keys and file it, "
            "from the next day you can stay even if the owner changes.",
        ),
    ),
    Term(
        "lease.fixed_date",
        "확정일자",
        "lease",
        r"확정 ?일자",
        "계약서에 ‘이 날짜에 이 계약서가 있었다’는 도장을 받는 일이에요.",
        "입주와 전입신고에 더해 확정일자까지 받아야, 집이 경매로 넘어갔을 때 나보다 늦게 권리를 올린 사람보다 "
        "먼저 보증금을 돌려받을 수 있어요(우선변제권). 주민센터·등기소나 인터넷등기소에서 받을 수 있어요.",
        "확정일자를 받았나요? 전입신고와 같은 날 받는 것이 좋아요.",
        "주택임대차보호법 제3조의2 · 제3조의6",
        (),
        (
            "Fixed-date stamp",
            "An official stamp proving the contract existed on that date. With move-in and address registration "
            "it gives you priority over later creditors if the home is auctioned.",
        ),
    ),
    Term(
        "lease.opposability",
        "대항력",
        "lease",
        r"대항력",
        "집주인이 바뀌어도 새 집주인에게 ‘계약 기간까지 살겠다, 보증금을 돌려 달라’고 말할 수 있는 힘이에요.",
        "집을 넘겨받고 전입신고를 마친 다음 날 0시부터 생겨요. "
        "그 전에 등기부에 올라간 근저당권이 있으면 그 권리가 나보다 앞서요.",
        "",
        "주택임대차보호법 제3조 제1항",
        (),
        (
            "Opposability",
            "The power to keep your lease against a new owner. It starts the day after you move in and "
            "register your address.",
        ),
    ),
    Term(
        "lease.priority",
        "우선변제권",
        "lease",
        r"우선 ?변제권?",
        "집이 경매나 공매로 팔렸을 때, 나보다 늦은 권리자보다 먼저 보증금을 돌려받을 권리예요.",
        "대항력(입주와 전입신고)을 갖추고 계약서에 확정일자를 받아야 생겨요. "
        "순서는 등기부에 권리가 올라간 날짜와 내 확정일자를 견주어 정해져요.",
        "",
        "주택임대차보호법 제3조의2 제2항",
        ("우선변제",),
        (
            "Priority repayment right",
            "The right to be repaid before later creditors when the home is sold at auction. "
            "It needs move-in, address registration and a fixed-date stamp.",
        ),
    ),
    Term(
        "lease.small_tenant",
        "최우선변제 (소액임차인)",
        "lease",
        r"최우선 ?변제권?|소액 ?임차인|소액 ?보증금",
        "보증금이 적은 세입자는 일정 금액까지는 다른 권리자보다 가장 먼저 돌려받을 수 있어요.",
        "보증금이 지역별 기준 금액 이하여야 하고, 경매 신청이 등기되기 전에 입주와 전입신고를 마쳐야 해요. "
        "기준 금액과 돌려받는 한도는 지역과 시기에 따라 달라요.",
        "내 보증금이 우리 지역의 소액임차인 기준에 들어가나요?",
        "주택임대차보호법 제8조 · 시행령 제10조 · 제11조",
        ("소액임차인", "최우선변제권"),
        (
            "Small-deposit tenant protection",
            "Tenants with a small deposit are repaid a set amount ahead of everyone else. "
            "The thresholds depend on region and date.",
        ),
    ),
    Term(
        "lease.implied_renewal",
        "묵시적 갱신",
        "lease",
        r"묵시적 ?갱신|묵시의 ?갱신|묵시 ?갱신",
        "계약이 끝나기 전에 서로 아무 말이 없으면, 같은 조건으로 계약이 다시 이어지는 것이에요.",
        "집주인은 끝나기 6개월 전부터 2개월 전까지, 세입자는 2개월 전까지 ‘그만하겠다·조건을 바꾸겠다’고 "
        "알리지 않으면 2년 더 이어진 것으로 봐요. 이렇게 이어진 뒤에는 세입자가 언제든 해지를 알릴 수 있고, "
        "알린 날부터 3개월 뒤에 끝나요.",
        "계약이 끝나는 날의 2개월 전이 언제인가요? 그 전에 뜻을 알려야 해요.",
        "주택임대차보호법 제6조 · 제6조의2",
        ("자동 갱신", "자동 연장"),
        (
            "Implied renewal",
            "If neither side says anything before the term ends, the lease continues on the same terms for "
            "two more years. The tenant can then leave with three months' notice.",
        ),
    ),
    Term(
        "lease.renewal_right",
        "계약갱신요구권",
        "lease",
        r"계약 ?갱신 ?요구권?|갱신 ?요구권|갱신 ?청구권",
        "세입자가 ‘한 번 더 살겠다’고 요구할 수 있는 권리예요. 한 번 쓸 수 있고, 쓰면 2년이 늘어나요.",
        "계약이 끝나기 6개월 전부터 2개월 전까지 요구해야 해요. 집주인은 본인이나 가족이 직접 살려는 경우처럼 "
        "법에 정해진 이유가 있을 때만 거절할 수 있어요. "
        "이 권리를 포기하게 하는 약정은 세입자에게 불리해 효력이 없다고 정해져 있어요.",
        "갱신을 요구할 수 있는 기간(끝나기 6개월~2개월 전)이 언제인가요?",
        "주택임대차보호법 제6조의3 · 제10조",
        ("갱신요구권", "갱신청구권"),
        (
            "Right to request renewal",
            "A tenant's right to ask once for two more years, 6 to 2 months before the term ends. "
            "The landlord can refuse only for reasons listed in law.",
        ),
    ),
    Term(
        "lease.rent_cap",
        "차임 증액 한도 (5%)",
        "lease",
        r"전월세 ?상한제?|증액 ?청구|차임 ?증액|보증금 ?증액",
        "계약을 이어 가면서 월세나 보증금을 올리더라도 5%를 넘길 수 없어요.",
        "올릴 수 있는 폭은 약정한 차임이나 보증금의 20분의 1(5%)까지이고, 올린 뒤 1년 안에는 다시 올릴 수 없어요. "
        "시·도 조례로 더 낮게 정한 곳도 있어요.",
        "",
        "주택임대차보호법 제7조 · 시행령 제8조",
        ("전월세상한제", "5% 상한"),
        (
            "Rent increase cap (5%)",
            "During the lease or on renewal, rent or deposit can rise by at most 5%, and not again within a year.",
        ),
    ),
    Term(
        "lease.restoration",
        "원상복구 (원상회복)",
        "lease",
        r"원상 ?복구|원상 ?회복|원래의 ?상태로 ?복구|원래의 ?상태로 ?회복",
        "집을 나갈 때 처음 빌렸을 때의 상태로 돌려놓는 일이에요.",
        "세입자가 부수거나 바꾼 것은 되돌려 놓아야 하지만, 평범하게 살면서 생긴 낡음(벽지 변색·못 자국 같은 "
        "생활 흔적)까지 새것처럼 만들 의무는 없다고 보는 것이 보통이에요. 어디까지가 범위인지가 자주 다퉈져요.",
        "원상복구의 범위가 적혀 있나요? 입주할 때 집 상태를 사진으로 남겨 두세요.",
        "민법 제615조 · 제654조(원상회복)",
        ("원상회복",),
        (
            "Restoration to original condition",
            "Returning the home as you received it. Damage you caused must be fixed, but ordinary wear and "
            "tear normally need not be made new.",
        ),
    ),
    Term(
        "lease.repair",
        "수선 (수리) 의무",
        "lease",
        r"수선 ?의무|수선",
        "집을 쓸 수 있는 상태로 고쳐서 유지할 책임이에요.",
        "보일러·배관·누수 같은 큰 고장은 집주인이, 전구 같은 사소한 소모품은 세입자가 맡는 것이 보통이에요. "
        "특약으로 범위를 바꿔 두었는지 확인하세요.",
        "큰 수리와 작은 수리를 누가 맡는지 적혀 있나요?",
        "민법 제623조(임대인의 수선 의무)",
        ("수리",),
        (
            "Duty to repair",
            "Keeping the home fit to live in. Major defects are normally the landlord's job, "
            "small consumables the tenant's.",
        ),
        _L,
    ),
    Term(
        "lease.sublease",
        "전대",
        "lease",
        r"전대차|전대(?=할|하|를|인|의| ?금지| ?동의)",
        "빌린 집을 세입자가 다른 사람에게 다시 빌려주는 것이에요.",
        "집주인의 동의 없이 전대하면 집주인이 계약을 끝낼 수 있어요.",
        "",
        "민법 제629조",
        ("전대차", "재임대"),
        (
            "Sublease",
            "The tenant renting the home out to someone else. Without the landlord's consent, "
            "the landlord may end the contract.",
        ),
    ),
    Term(
        "lease.broker_fee",
        "중개보수",
        "lease",
        r"중개 ?보수|중개 ?수수료|복비",
        "공인중개사에게 내는 수수료예요. 흔히 ‘복비’라고 불러요.",
        "거래 금액에 따라 받을 수 있는 한도가 정해져 있고, 그 안에서 중개사와 협의해요. "
        "계약 기간 중에 나가면서 다음 세입자를 구하는 중개보수를 누가 내는지는 자주 다퉈지는 부분이에요.",
        "중개보수가 한도 안인가요? 중간에 나갈 때 중개보수를 누가 내는지 적혀 있나요?",
        "공인중개사법 제32조",
        ("복비", "중개수수료"),
        (
            "Brokerage fee",
            "The agent's commission. There is a legal ceiling by transaction amount, negotiable below it.",
        ),
    ),
    Term(
        "lease.disclosure",
        "중개대상물 확인·설명서",
        "lease",
        r"확인[·ㆍ. ]?설명서",
        "공인중개사가 집의 권리관계와 시설 상태를 확인해 적어 주는 서류예요. 계약서와 함께 받아요.",
        "등기부의 권리관계, 먼저 들어온 세입자, 세금 체납 확인 같은 칸이 있어요. "
        "빈칸이나 ‘해당 없음’으로 넘어간 칸이 없는지 보세요.",
        "확인·설명서를 받았고 빈칸이 없나요?",
        "공인중개사법 제25조",
        (),
        (
            "Broker's disclosure statement",
            "A form where the agent records the home's legal status and condition. "
            "You should receive it with the contract.",
        ),
    ),
    Term(
        "lease.maintenance_fee",
        "관리비",
        "lease",
        r"관리비",
        "월세와 따로, 건물 청소·공용 전기·수도 같은 데 쓰려고 다달이 걷는 돈이에요.",
        "금액과 포함 항목(수도·인터넷·청소 등)이 적혀 있지 않으면, 나중에 올리거나 항목을 늘려도 다투기 어려워요.",
        "관리비가 얼마이고 무엇이 포함되는지 적혀 있나요?",
        "",
        (),
        (
            "Maintenance fee",
            "A monthly charge, separate from rent, for shared costs. Check the amount and what it covers.",
        ),
    ),
    Term(
        "lease.long_term_repair",
        "장기수선충당금",
        "lease",
        r"장기 ?수선 ?충당금",
        "아파트 같은 공동주택에서 큰 수리(승강기·외벽 등)에 대비해 모으는 돈이에요. 원래 집주인이 내는 돈이에요.",
        "관리비에 섞여 세입자가 대신 내 왔다면, 이사 나갈 때 집주인에게 돌려 달라고 할 수 있어요. "
        "관리사무소에서 낸 금액의 확인서를 받을 수 있어요.",
        "나갈 때 그동안 낸 장기수선충당금을 돌려받기로 했나요?",
        "공동주택관리법 제30조",
        (),
        (
            "Long-term repair reserve",
            "A fund for major building repairs that the owner must pay. "
            "If you paid it through your fees, you can claim it back when you leave.",
        ),
    ),
    Term(
        "lease.account_holder",
        "예금주",
        "lease",
        r"예금주",
        "그 계좌의 주인이에요.",
        "보증금은 집주인 본인 이름의 계좌로 보내는 것이 안전해요. 예금주가 다르면 이유를 묻고 기록으로 남기세요.",
        "예금주가 임대인 본인인가요?",
        "",
        ("계좌 명의",),
        (
            "Account holder",
            "The owner of the bank account. Send the deposit only to an account in the landlord's own name.",
        ),
    ),
    Term(
        "lease.registration_order",
        "임차권등기명령",
        "lease",
        r"임차권 ?등기 ?명령|임차권 ?등기",
        "계약이 끝났는데 보증금을 못 받은 채 이사해야 할 때, 법원에 신청해 등기부에 "
        "‘보증금을 못 받은 세입자가 있다’고 올려 두는 제도예요.",
        "등기가 올라간 뒤에는 이사를 가고 주소를 옮겨도 대항력과 우선변제권이 그대로 유지돼요. "
        "등기가 실제로 올라간 것을 확인한 뒤에 이사해야 해요.",
        "",
        "주택임대차보호법 제3조의3",
        (),
        (
            "Tenancy registration order",
            "A court order recording your unpaid deposit on the register, "
            "so you keep your priority even after moving out.",
        ),
    ),
    Term(
        "lease.deposit_guarantee",
        "전세보증금 반환보증",
        "lease",
        r"전세 ?보증금 ?반환 ?보증|보증금 ?반환 ?보증|반환 ?보증 ?보험|반환 ?보증|전세 ?보증 ?보험",
        "집주인이 보증금을 돌려주지 못할 때 보증기관이 대신 돌려주는, 보험 같은 상품이에요.",
        "주택도시보증공사(HUG)·한국주택금융공사(HF)·SGI서울보증 등에서 가입해요. "
        "집값에 견준 보증금과 앞선 빚의 비율 같은 가입 조건이 있어, 계약 전에 가입할 수 있는 집인지 확인하는 것이 좋아요.",
        "이 집이 반환보증에 가입할 수 있는 조건인가요? 보증료는 누가 내나요?",
        "",
        ("전세보증보험", "보증보험"),
        (
            "Deposit return guarantee",
            "Insurance-like cover: if the landlord cannot return your deposit, "
            "the guarantor pays you. Check eligibility before signing.",
        ),
    ),
    Term(
        "lease.report",
        "주택 임대차 계약 신고",
        "lease",
        r"임대차 ?계약 ?신고|임대차 ?신고|전월세 ?신고",
        "전·월세 계약을 맺으면 30일 안에 주민센터나 온라인으로 신고하는 제도예요.",
        "보증금이 6천만 원을 넘거나 월세가 30만 원을 넘는 계약이 대상이에요(일부 군 지역은 제외). "
        "계약서를 내고 신고하면 확정일자도 함께 받은 것으로 처리돼요. 신고하지 않으면 과태료가 나올 수 있어요.",
        "계약한 날부터 30일이 언제인가요?",
        "부동산 거래신고 등에 관한 법률 제6조의2 · 제6조의5",
        ("전월세신고제",),
        (
            "Lease report",
            "Reporting a housing lease to the local office within 30 days (deposit over ₩60M or "
            "rent over ₩300k). Filing with the contract also gives you the fixed-date stamp.",
        ),
    ),
    Term(
        "lease.multi_unit",
        "다가구·다세대주택",
        "lease",
        r"다가구 ?주택|다세대 ?주택|다가구|다세대",
        "다세대주택은 호실마다 주인이 따로 있을 수 있는 건물, 다가구주택은 건물 전체가 한 사람 것인 단독주택이에요.",
        "다가구주택은 등기부가 건물 전체에 하나뿐이라, 먼저 들어온 다른 세입자들의 보증금이 얼마인지 확인해야 해요. "
        "주민센터에서 확정일자 부여현황과 전입세대 확인서를 받을 수 있어요.",
        "다가구주택이라면 먼저 들어온 세입자들의 보증금 합계를 확인했나요?",
        "주택임대차보호법 제3조의6(임대차 정보 제공)",
        (),
        (
            "Multi-household / multi-unit house",
            "In a multi-unit building each unit has its own register; a "
            "multi-household house has one register for the whole building, so check other tenants' deposits.",
        ),
    ),
    # ================================================================== 등기부
    Term(
        "registry.certificate",
        "등기사항전부증명서 (등기부등본)",
        "registry",
        r"등기사항 ?전부 ?증명서|등기사항 ?일부 ?증명서|등기사항 ?증명서|등기부 ?등본|등기부",
        "집의 주인이 누구인지, 그 집을 담보로 빌린 돈이나 압류가 있는지를 적어 둔 공적인 기록이에요.",
        "표제부(건물 정보)·갑구(소유권)·을구(근저당 등 그 밖의 권리)로 나뉘어요. "
        "언제 뗀 것인지가 중요해요 — 계약 직전과 잔금 직전에 새로 떼어 보세요. 인터넷등기소에서 누구나 뗄 수 있어요.",
        "오늘 뗀 등기부인가요? ‘말소사항 포함’으로 뗐나요?",
        "부동산등기법 제19조",
        ("등기부등본", "등기부"),
        (
            "Property register certificate",
            "The public record of who owns the property and what mortgages or "
            "seizures sit on it. Get a fresh copy right before signing and before paying.",
        ),
    ),
    Term(
        "registry.title",
        "표제부",
        "registry",
        r"표 ?제 ?부",
        "등기부의 첫 부분으로, 건물의 주소·면적·구조 같은 기본 정보가 적혀 있어요.",
        "계약서에 적힌 주소·동·호수·면적이 표제부와 같은지 맞춰 보세요. 다르면 전입신고를 해도 보호받지 못할 수 있어요.",
        "계약서의 주소·호수가 표제부와 같은가요?",
        "",
        (),
        (
            "Title section",
            "The first part of the register: address, size and structure. Make sure it matches the contract exactly.",
        ),
    ),
    Term(
        "registry.section_a",
        "갑구",
        "registry",
        r"【 ?갑 ?구 ?】|\[ ?갑 ?구 ?\]|갑구",
        "등기부에서 ‘이 집의 주인이 누구인지’를 적는 부분이에요.",
        "주인이 바뀐 내력과 함께 가압류·압류·가처분·경매개시결정·신탁처럼 소유권을 묶어 두는 기록도 여기에 올라와요. "
        "맨 아래의 현재 소유자가 계약 상대와 같은 사람인지 보세요.",
        "갑구의 현재 소유자가 임대인과 같은가요? 가압류·압류·신탁이 있나요?",
        "",
        (),
        (
            "Section A (ownership)",
            "The part of the register showing the owner and anything restricting "
            "ownership, such as seizures or trusts.",
        ),
    ),
    Term(
        "registry.section_b",
        "을구",
        "registry",
        r"【 ?을 ?구 ?】|\[ ?을 ?구 ?\]|을구(?=에|의|란|와|를|는|가|도|,| ?[(0-9]| ?순위| ?사항)",
        "등기부에서 소유권 말고 다른 권리, 곧 근저당권·전세권 같은 것을 적는 부분이에요.",
        "여기에 적힌 근저당권의 채권최고액을 모두 더하고 내 보증금을 더했을 때 집값에 가까워지면, "
        "경매로 넘어갔을 때 보증금을 다 돌려받지 못할 수 있어요.",
        "을구에 근저당권이 있나요? 채권최고액의 합계는 얼마인가요?",
        "",
        (),
        (
            "Section B (other rights)",
            "The part of the register listing mortgages and other rights. "
            "Add up the maximum secured amounts and compare with the home's value.",
        ),
    ),
    Term(
        "registry.mortgage",
        "근저당권",
        "registry",
        r"근저당권 ?설정|근저당권자|근저당권|근저당|저당권",
        "집주인이 이 집을 담보로 돈을 빌렸다는 표시예요. "
        "빚을 못 갚으면 돈을 빌려준 쪽이 집을 경매에 넘겨 먼저 돈을 가져갈 수 있어요.",
        "내가 전입신고와 확정일자를 받기 전에 올라간 근저당권은 나보다 앞서요. "
        "잔금을 치르면서 갚아서 지우기로(말소) 했다면 실제로 지워졌는지 등기부로 확인해야 해요.",
        "근저당권이 몇 건이고 채권최고액 합계가 얼마인가요? 잔금 때 말소하기로 했나요?",
        "민법 제357조(근저당)",
        ("저당권", "근저당"),
        (
            "Mortgage (maximum-amount mortgage)",
            "A sign that the owner borrowed against the home. "
            "If the loan is not repaid, the lender can force a sale and is paid first.",
        ),
    ),
    Term(
        "registry.max_claim",
        "채권최고액",
        "registry",
        r"채권 ?최고액",
        "근저당권으로 담보하는 빚의 가장 큰 한도예요. 실제로 빌린 돈보다 크게(보통 120~130%) 적어요.",
        "실제 남은 빚은 이보다 적을 수 있지만, 경매에서는 이 금액까지 먼저 가져갈 수 있다고 보고 계산하는 것이 안전해요.",
        "채권최고액의 합계에 내 보증금을 더하면 집값의 얼마쯤인가요?",
        "민법 제357조(근저당)",
        (),
        (
            "Maximum secured amount",
            "The ceiling of debt a mortgage covers, usually 120–130% of the loan. Assume this much is paid before you.",
        ),
    ),
    Term(
        "registry.provisional_seizure",
        "가압류",
        "registry",
        r"가압류",
        "돈을 받을 사람이 재판에 앞서 집주인의 재산을 팔지 못하게 미리 묶어 둔 것이에요.",
        "집주인에게 갚지 못한 빚이나 다툼이 있다는 신호예요. "
        "가압류가 있는 집은 경매로 넘어갈 위험이 있어, 계약 전에 풀렸는지(말소) 확인해야 해요.",
        "가압류가 말소됐나요? 청구금액은 얼마인가요?",
        "민사집행법 제276조",
        (),
        (
            "Provisional seizure",
            "A court freeze placed on the owner's property by a creditor before trial — "
            "a sign of unpaid debt or a dispute.",
        ),
    ),
    Term(
        "registry.seizure",
        "압류",
        "registry",
        r"압류",
        "세금이나 빚을 내지 않아, 국가나 법원이 재산을 마음대로 처분하지 못하게 묶은 것이에요.",
        "등기부의 압류는 주로 세금·건강보험료 체납 때문에 생겨요. 세금은 나중에 생긴 것도 보증금보다 먼저 "
        "가져가는 경우가 있어 주의해야 해요. 고지서·독촉장을 받고도 내지 않으면 내 재산(통장·보증금)도 압류될 수 있어요.",
        "압류한 기관이 어디이고, 풀렸나요(말소)?",
        "국세징수법 제31조 · 민사집행법 제83조",
        (),
        (
            "Seizure (attachment)",
            "A freeze on property for unpaid taxes or debts. "
            "Tax claims can sometimes rank ahead of a tenant's deposit.",
        ),
    ),
    Term(
        "registry.injunction",
        "가처분",
        "registry",
        r"가처분",
        "소유권 등을 두고 다툼이 있어, 재판이 끝날 때까지 집을 팔거나 넘기지 못하게 묶어 둔 것이에요.",
        "가처분을 건 사람이 재판에서 이기면 그 뒤에 맺은 계약이 무효가 될 수 있어요.",
        "가처분이 말소됐나요?",
        "민사집행법 제300조",
        (),
        (
            "Provisional injunction",
            "A court order barring sale or transfer while ownership is disputed. "
            "Later contracts may be voided if the claimant wins.",
        ),
    ),
    Term(
        "registry.auction",
        "경매",
        "registry",
        r"경매 ?개시 ?결정|임의 ?경매|강제 ?경매|경매|공매",
        "빚을 갚지 못한 집을 법원이 강제로 팔아 그 돈으로 빚을 갚게 하는 절차예요.",
        "등기부에 ‘경매개시결정’이 있으면 이미 경매가 시작된 집이에요. 팔린 돈은 권리의 순서대로 나눠 가지므로, "
        "내 순서가 뒤면 보증금을 다 못 받을 수 있어요. 세금 체납으로 파는 것은 공매라고 해요.",
        "등기부에 경매개시결정이 있나요?",
        "민사집행법 제80조 · 제264조",
        ("경매개시결정", "임의경매", "강제경매", "공매"),
        (
            "Auction",
            "A forced sale to repay debts. Proceeds are shared in order of priority, "
            "so a late rank may not recover the full deposit.",
        ),
    ),
    Term(
        "registry.trust",
        "신탁",
        "registry",
        r"신탁 ?등기|신탁 ?원부|수탁자|위탁자|신탁",
        "집의 소유권을 신탁회사에 맡겨 둔 상태예요. 등기부의 주인은 신탁회사(수탁자)예요.",
        "이런 집은 원래 주인(위탁자)과만 계약하면 보호받지 못할 수 있어요. "
        "신탁원부를 떼어 누가 빌려줄 권한이 있는지 보고, 신탁회사의 동의서를 받아야 해요.",
        "신탁원부를 확인했나요? 신탁회사(수탁자)의 임대 동의가 있나요?",
        "신탁법 제4조 · 부동산등기법 제81조",
        ("신탁원부", "수탁자", "위탁자"),
        (
            "Trust",
            "Ownership is held by a trust company. A lease signed only with the original owner may be "
            "unprotected — get the trustee's consent.",
        ),
    ),
    Term(
        "registry.jeonse_right",
        "전세권",
        "registry",
        r"전세권 ?설정|전세권자|전세권",
        "전세금을 내고 남의 집을 쓰는 권리를 등기부에 올린 것이에요.",
        "전세권이 등기돼 있으면 전입신고·확정일자 없이도 순서가 보호되고, 보증금을 못 받으면 바로 경매를 "
        "신청할 수 있어요. 등기부 을구에 다른 사람의 전세권이 있으면 나보다 앞선 권리예요.",
        "을구에 다른 사람의 전세권이 있나요?",
        "민법 제303조 · 제318조",
        (),
        (
            "Registered lease right (jeonse-gwon)",
            "A lease right recorded on the register. "
            "It protects your rank without the stamp and lets you apply for auction directly.",
        ),
    ),
    Term(
        "registry.senior",
        "선순위",
        "registry",
        r"선순위",
        "나보다 먼저 권리를 올려, 돈을 나눌 때 나보다 앞서는 것을 말해요.",
        "먼저 올라간 근저당권이나 먼저 들어온 세입자의 보증금이 선순위예요. "
        "다가구주택은 다른 세입자들의 보증금 합계도 확인해야 해요.",
        "나보다 앞선 근저당과 보증금의 합계가 얼마인가요?",
        "",
        ("후순위",),
        (
            "Senior (prior-ranking) claim",
            "A right recorded before yours, paid before you. Check earlier mortgages and earlier tenants' deposits.",
        ),
    ),
    Term(
        "registry.cancel",
        "말소",
        "registry",
        r"말소",
        "등기부에 올라 있던 권리를 지우는 것이에요. 지워진 권리는 줄이 그어져 표시돼요.",
        "빚을 다 갚으면 근저당권을 말소해요. ‘잔금 때 말소한다’고 약속했다면, "
        "잔금 뒤에 등기부를 다시 떼어 실제로 지워졌는지 확인하세요.",
        "말소하기로 한 권리가 실제로 지워졌나요?",
        "",
        (),
        (
            "Cancellation (of a registered right)",
            "Removing a right from the register, shown struck through. "
            "If cancellation was promised, verify it on a fresh copy.",
        ),
    ),
    Term(
        "registry.transfer",
        "소유권이전",
        "registry",
        r"소유권 ?이전|소유권 ?보존",
        "집의 주인이 바뀌어(또는 처음으로) 등기부에 주인으로 올라가는 것이에요.",
        "갑구의 마지막 ‘소유권이전’에 적힌 사람이 지금의 주인이에요. "
        "최근에 주인이 바뀌었거나 곧 바뀔 예정이라면, 새 주인이 보증금을 돌려줄 의무를 이어받는지 확인하세요.",
        "지금의 소유자가 누구인가요? 계약 상대와 같은가요?",
        "",
        ("소유권보존",),
        (
            "Transfer of ownership",
            "A change of owner recorded on the register. The last entry shows the current owner.",
        ),
    ),
    Term(
        "registry.owner",
        "소유자",
        "registry",
        r"소유자|공유자",
        "등기부에 주인으로 올라 있는 사람이에요.",
        "임대차 계약은 소유자(또는 권한을 받은 대리인)와 맺어야 해요. "
        "여러 명이 함께 가진 집(공유)이면 지분의 과반수를 가진 사람들의 동의가 필요해요.",
        "소유자의 이름이 임대인과 같은가요? 함께 가진 집이라면 과반 지분과 계약하나요?",
        "민법 제265조(공유물의 관리)",
        ("공유자", "공동소유"),
        (
            "Owner",
            "The person recorded as owner. Sign with the owner or a properly authorised agent; "
            "co-owned homes need consent of a majority share.",
        ),
    ),
    Term(
        "registry.debtor",
        "채무자·채권자",
        "registry",
        r"채무자|채권자",
        "채무자는 돈을 갚아야 하는 사람, 채권자는 돈을 받을 사람이에요.",
        "등기부의 근저당권·가압류에 적힌 채무자가 집주인인지, 채권자(은행·개인·대부업체)가 누구인지 보면 "
        "집주인의 빚 사정을 짐작할 수 있어요.",
        "",
        "",
        (),
        (
            "Debtor / creditor",
            "The debtor owes money; the creditor is owed. "
            "On a register they show whose debt is secured on the home and to whom.",
        ),
    ),
    Term(
        "registry.unit",
        "집합건물 (전유부분·대지권)",
        "registry",
        r"집합 ?건물|전유 ?부분|대지권|별도 ?등기",
        "아파트·빌라·오피스텔처럼 한 건물 안의 호실을 따로 가질 수 있는 건물이 집합건물이에요. "
        "내가 혼자 쓰는 호실이 전유부분, 건물이 선 땅을 쓸 권리가 대지권이에요.",
        "등기부에 ‘대지권 미등기’나 ‘토지 별도등기 있음’이 적혀 있으면 땅에 관한 권리관계를 따로 확인해야 해요.",
        "대지권이 등기돼 있나요? 별도등기 표시가 있나요?",
        "집합건물의 소유 및 관리에 관한 법률 제20조",
        ("전유부분", "대지권", "별도등기"),
        (
            "Condominium unit (exclusive part, land right)",
            "In a multi-unit building each unit is owned separately, "
            "with a share of the land. Notes about unregistered or separate land rights need a closer look.",
        ),
    ),
    Term(
        "registry.viewed_at",
        "열람일시",
        "registry",
        r"열람 ?일시",
        "이 등기부를 언제 떼어 본 것인지 알려 주는 시각이에요.",
        "등기부는 그 시각까지의 기록만 보여 줘요. 그 뒤에 근저당이나 가압류가 새로 올라갔을 수 있으니, "
        "계약 직전과 잔금 직전에 새로 떼어 보세요.",
        "오늘 뗀 것인가요?",
        "",
        ("발급일시",),
        (
            "Viewing time",
            "When this copy was printed. Anything recorded later is not shown, "
            "so get a fresh copy before signing and paying.",
        ),
    ),
    # ================================================================== 세금
    Term(
        "tax.notice",
        "납부고지서",
        "tax",
        r"납 ?부 ?고 ?지 ?서|납세 ?고지서|고지서|납부서",
        "‘이 세금(요금)을 이 날까지 얼마 내라’고 알리는 문서예요.",
        "세목(무슨 세금인지)·귀속(언제 것인지)·낼 금액·납부기한을 원문에서 확인하세요. "
        "세금 고지에 동의하지 않으면 받은 날부터 90일 안에 이의를 제기할 수 있어요.",
        "세목·금액·납부기한이 맞나요? 이미 낸 것은 아닌가요?",
        "국세징수법(납부고지)",
        ("납세고지서", "납부서"),
        (
            "Payment notice",
            "A document telling you which tax or charge, how much and by when. "
            "For taxes you can object within 90 days of receiving it.",
        ),
    ),
    Term(
        "tax.due",
        "납부기한",
        "tax",
        r"납부 ?기한|납기",
        "세금·요금을 이 날까지 내야 한다는 날짜예요.",
        "기한이 지나면 가산세·가산금·연체료가 붙기 시작해요. 세금은 기한이 토요일·공휴일이면 그다음 평일까지로 늘어나요. "
        "사정이 어려우면 기한 전에 ‘납부기한 연장’을 신청할 수 있는 경우가 있어요.",
        "납부기한이 며칠인가요? 원문의 날짜와 직접 맞춰 보세요.",
        "국세기본법 제5조(기한의 특례)",
        ("납기", "납기일"),
        (
            "Payment deadline",
            "The date by which you must pay. After it, penalties start. "
            "A tax deadline on a weekend or holiday moves to the next working day.",
        ),
    ),
    Term(
        "tax.item",
        "세목",
        "tax",
        r"세목",
        "무슨 세금인지를 나타내는 이름이에요(부가가치세·종합소득세·재산세 등).",
        "같은 달에 여러 세목의 고지서가 올 수 있어요. 세목과 귀속 기간으로 어떤 세금인지 구분하세요.",
        "",
        "",
        (),
        ("Tax item", "The name of the tax being charged, such as VAT or income tax."),
    ),
    Term(
        "tax.period",
        "귀속",
        "tax",
        r"귀속",
        "이 세금이 어느 기간의 소득·매출에 대한 것인지를 뜻해요.",
        "‘2025년 귀속 종합소득세’는 2025년 한 해 동안 번 소득에 대한 세금이라는 뜻이에요. "
        "부가가치세는 1기(1~6월)와 2기(7~12월)로 나눠요.",
        "",
        "",
        ("과세기간",),
        ("Attribution period", "The period the tax relates to — '2025 attribution' means income earned in 2025."),
    ),
    Term(
        "tax.amount",
        "세액",
        "tax",
        r"납부할 ?세액|세액",
        "내야 할 세금의 금액이에요.",
        "고지서의 ‘납부할 세액’이 실제로 내는 금액이에요. 기한이 지나면 여기에 가산세가 더해져요.",
        "",
        "",
        (),
        ("Tax amount", "The amount of tax to pay. After the deadline, penalty tax is added to it."),
    ),
    Term(
        "tax.vat",
        "부가가치세",
        "tax",
        r"부가가치세|부가세",
        "물건이나 서비스를 팔 때 값에 붙는 세금(보통 10%)이에요. 손님에게 받아 두었다가 사업자가 나라에 내요.",
        "판 것에 붙은 세금(매출세액)에서 살 때 낸 세금(매입세액)을 빼고 내요. 일반과세자는 1월과 7월에 확정신고를 하고, "
        "4월과 10월에는 세무서가 미리 계산해 보낸 예정고지 금액을 내는 것이 보통이에요. 간이과세자는 1년에 한 번 1월에 신고해요.",
        "신고·납부 기한이 언제인가요? 귀속(몇 년 몇 기)이 맞나요?",
        "부가가치세법 제48조 · 제49조 · 제67조",
        ("부가세", "VAT"),
        (
            "Value-added tax (VAT)",
            "A 10% tax on sales that the business collects and pays over, after subtracting "
            "VAT paid on purchases. Filed in January and July; instalments are billed in April and October.",
        ),
    ),
    Term(
        "tax.income",
        "종합소득세",
        "tax",
        r"종합 ?소득세|종소세",
        "한 해 동안 번 소득(사업·근로·이자 등)을 모두 합쳐 내는 세금이에요. 다음 해 5월에 신고하고 내요.",
        "사업자는 매출에서 비용을 뺀 소득에 대해 내요. 성실신고확인 대상자는 6월 말까지예요. "
        "11월에는 세무서가 미리 계산해 보내는 중간예납 고지가 있어요.",
        "신고 대상 연도(귀속)가 맞나요? 기한이 언제인가요?",
        "소득세법 제65조 · 제70조",
        ("종소세",),
        (
            "Comprehensive income tax",
            "The yearly tax on all your income, filed and paid in May of the following "
            "year; an interim payment is billed in November.",
        ),
    ),
    Term(
        "tax.withholding",
        "원천징수",
        "tax",
        r"원천 ?징수|원천세",
        "월급이나 대가를 줄 때 세금을 미리 떼어 두었다가, 주는 쪽이 대신 내는 것이에요.",
        "직원 월급에서 뗀 세금은 다음 달 10일까지 신고하고 내야 해요. "
        "직원이 20명 이하인 사업장은 승인을 받아 반년에 한 번(7월·1월 10일) 낼 수 있어요.",
        "",
        "소득세법 제127조 · 제128조",
        ("원천세",),
        (
            "Withholding tax",
            "Tax the payer deducts from wages or fees and pays to the tax office — by the 10th of the following month.",
        ),
    ),
    Term(
        "tax.penalty_tax",
        "가산세",
        "tax",
        r"가산세",
        "세금을 늦게 신고하거나 늦게·적게 냈을 때 벌로 더 붙는 세금이에요.",
        "신고를 안 하면 내야 할 세금의 20%, 적게 신고하면 10%가 붙는 것이 기본이고(일부러 속였으면 40%), "
        "늦게 내면 하루 단위로 납부지연가산세가 더 붙어요. 기한이 지난 뒤라도 빨리 신고할수록 깎아 줘요.",
        "어떤 가산세가 얼마나 붙는다고 적혀 있나요?",
        "국세기본법 제47조의2 · 제47조의3 · 제47조의4 · 제48조",
        (),
        (
            "Penalty tax",
            "Extra tax for filing or paying late or too little — typically 20% for not filing, "
            "10% for under-reporting, plus a daily late-payment charge.",
        ),
    ),
    Term(
        "tax.late_penalty",
        "납부지연가산세",
        "tax",
        r"납부 ?지연 ?가산세|납부 ?불성실 ?가산세",
        "세금을 기한까지 내지 않으면 기한 다음 날부터 하루 단위로 붙는 가산세예요.",
        "안 낸 세금 × 지난 날수 × 하루 0.022%로 계산하고, 고지서를 받고도 그 기한까지 안 내면 "
        "안 낸 세금의 3%가 한 번 더 붙어요. 하루라도 빨리 낼수록 줄어요.",
        "납부기한이 언제이고, 지금 내면 가산세가 얼마인가요?",
        "국세기본법 제47조의4(납부지연가산세)",
        (),
        (
            "Late-payment penalty tax",
            "A charge that grows each day after the due date (0.022% of the unpaid tax "
            "per day), plus 3% if a notice's deadline is also missed.",
        ),
    ),
    Term(
        "tax.preliminary",
        "예정고지·중간예납",
        "tax",
        r"예정 ?고지|예정 ?신고|중간 ?예납",
        "1년에 한두 번 내는 세금을 미리 나눠서 내도록 세무서가 계산해 보내는 것이에요.",
        "부가가치세 예정고지(4월·10월)와 종합소득세 중간예납(11월)이 있어요. 보통 직전 기간에 낸 세금의 절반이고, "
        "미리 낸 금액은 나중 확정신고 때 빼 줘요. 금액이 일정 기준보다 적으면 고지되지 않아요.",
        "",
        "부가가치세법 제48조 · 소득세법 제65조",
        ("예정신고", "중간예납"),
        (
            "Pre-assessed instalment",
            "An advance part-payment the tax office calculates for you (VAT in April and "
            "October, income tax in November). It is credited at final filing.",
        ),
    ),
    Term(
        "tax.explain",
        "해명 (소명) 요청",
        "tax",
        r"해명 ?자료|소명 ?자료|해명|소명",
        "기관이 ‘신고·제출한 내용과 가진 자료가 다르다’며 이유를 설명하고 증빙을 내라고 요청하는 것이에요.",
        "기한 안에 자료를 내서 차이를 설명하면 그대로 끝날 수 있고, 내지 않거나 설명이 받아들여지지 않으면 "
        "기관이 가진 자료대로 처리될 수 있어요(세무서라면 그 자료대로 세금이 매겨져요). "
        "무엇을, 어떤 방법으로 내야 하는지 원문에서 확인하세요. 세금 문제라면 세무사와 상의하는 것이 좋아요.",
        "제출기한과 내야 할 서류가 무엇인가요? 기한 연장을 요청할 수 있나요?",
        "",
        ("소명", "해명자료", "소명자료"),
        (
            "Request for explanation",
            "An office asks you to explain a mismatch and send evidence. "
            "If you do not answer in time, it may decide on its own data (for tax: assess the tax).",
        ),
    ),
    Term(
        "tax.data",
        "과세자료",
        "tax",
        r"과세 ?자료",
        "세무서가 세금을 매기는 데 쓰려고 모아 둔 자료예요(카드 매출·세금계산서·계좌 자료 등).",
        "내 신고와 과세자료가 다르면 해명을 요청받아요. 자료가 틀렸을 수도 있으니, 무엇이 얼마나 다른지 원문에서 확인하세요.",
        "",
        "",
        (),
        (
            "Taxation data",
            "Records the tax office holds about you — card sales, invoices, bank data — used to check your returns.",
        ),
    ),
    Term(
        "tax.revenue",
        "수입금액",
        "tax",
        r"수입 ?금액",
        "사업으로 벌어들인 매출의 합계예요. 비용을 빼기 전의 금액이에요.",
        "신용카드·현금영수증·세금계산서 자료가 세무서에 모이기 때문에, 신고한 수입금액과 차이가 나면 해명을 요청받을 수 있어요.",
        "",
        "",
        ("매출",),
        (
            "Gross receipts",
            "Total business sales before expenses. The tax office cross-checks it against card and invoice data.",
        ),
    ),
    Term(
        "tax.pre_notice",
        "과세예고통지",
        "tax",
        r"과세 ?예고 ?통지",
        "‘이만큼 세금을 매기려고 한다’고 미리 알려 주는 통지예요.",
        "받은 날부터 30일 안에 ‘과세전적부심사’를 청구해, 매기기 전에 다시 살펴 달라고 할 수 있어요.",
        "통지를 받은 날부터 30일이 언제인가요?",
        "국세기본법 제81조의15",
        (),
        (
            "Pre-assessment notice",
            "Advance notice of a tax the office intends to charge. You may request a review within 30 days.",
        ),
    ),
    Term(
        "tax.pre_review",
        "과세전적부심사",
        "tax",
        r"과세 ?전 ?적부 ?심사",
        "세금이 실제로 매겨지기 전에 ‘이 과세가 맞는지 다시 봐 달라’고 청구하는 절차예요.",
        "과세예고통지 등을 받은 날부터 30일 안에 청구해요.",
        "",
        "국세기본법 제81조의15",
        (),
        (
            "Pre-assessment review",
            "A request, within 30 days of the advance notice, to have the planned tax "
            "re-examined before it is charged.",
        ),
    ),
    Term(
        "tax.objection",
        "이의신청",
        "tax",
        r"이의 ?신청|이의 ?제기",
        "받은 처분(세금·과태료 등)이 잘못됐다고, 다시 판단해 달라고 하는 것이에요.",
        "세금은 고지서를 받은 날부터 90일 안에 해야 해요. 과태료는 통지를 받은 날부터 60일 안에 이의를 제기할 수 있어요. "
        "기한이 지나면 다투기 어려워져요.",
        "이의를 낼 수 있는 기한이 언제까지인가요?",
        "국세기본법 제61조 · 제66조 · 질서위반행위규제법 제20조",
        ("이의제기", "불복"),
        (
            "Objection",
            "Asking the authority to reconsider its decision. For taxes: within 90 days of the notice; "
            "for administrative fines: within 60 days.",
        ),
    ),
    Term(
        "tax.appeal",
        "심사청구·심판청구",
        "tax",
        r"심사 ?청구|심판 ?청구",
        "세금 처분을 받아들일 수 없을 때 국세청(심사청구)이나 조세심판원(심판청구)에 다시 판단해 달라고 하는 절차예요.",
        "처분을 안 날(통지를 받은 날)부터 90일 안에 해야 하고, 둘 중 하나를 골라요. "
        "이 절차를 거쳐야 행정소송을 할 수 있어요.",
        "청구 기한(90일)이 언제까지인가요?",
        "국세기본법 제56조 · 제61조 · 제68조",
        (),
        (
            "Request for review / tax appeal",
            "Appeals to the National Tax Service or the Tax Tribunal, within 90 days. "
            "One of them is required before going to court.",
        ),
    ),
    Term(
        "tax.correction",
        "경정청구",
        "tax",
        r"경정 ?청구",
        "세금을 실제보다 많이 신고하거나 냈을 때 돌려 달라고 청구하는 것이에요.",
        "원래의 신고 기한이 지난 뒤 5년 안에 할 수 있어요.",
        "",
        "국세기본법 제45조의2",
        (),
        (
            "Claim for correction (refund)",
            "Asking for tax back when you over-reported, within five years of the original filing deadline.",
        ),
    ),
    Term(
        "tax.amended",
        "수정신고·기한후신고",
        "tax",
        r"수정 ?신고|기한 ?후 ?신고",
        "수정신고는 적게 신고한 것을 스스로 고쳐 다시 신고하는 것, 기한후신고는 기한을 넘긴 뒤 늦게라도 신고하는 것이에요.",
        "세무서가 먼저 알려 오기 전에 스스로, 빨리 할수록 가산세를 많이 깎아 줘요.",
        "",
        "국세기본법 제45조 · 제45조의3 · 제48조",
        (),
        (
            "Amended / late return",
            "Fixing an under-reported return yourself, or filing after the deadline. "
            "The sooner you do it, the larger the penalty reduction.",
        ),
    ),
    Term(
        "tax.demand",
        "독촉",
        "tax",
        r"독촉장|독촉",
        "납부기한까지 내지 않았을 때 ‘이 날까지 다시 내라’고 보내는 통지예요.",
        "독촉장에 적힌 기한까지도 내지 않으면 재산(통장·보증금·부동산 등)을 압류하는 절차로 넘어갈 수 있어요.",
        "독촉장에 적힌 새 기한이 언제인가요?",
        "국세징수법 제10조 · 제31조",
        ("독촉장",),
        (
            "Demand notice",
            "A reminder sent after you miss the due date, with a new deadline. "
            "Missing that too can lead to seizure of assets.",
        ),
    ),
    Term(
        "tax.arrears",
        "체납",
        "tax",
        r"체납 ?처분|강제 ?징수|체납",
        "세금이나 공과금을 기한까지 내지 않은 상태예요.",
        "체납이 있으면 가산세가 계속 붙고, 재산 압류 같은 강제징수로 이어질 수 있어요. "
        "지원사업·대출·인허가에서 ‘체납 없음’을 요구하는 경우가 많아요(납세증명서).",
        "체납액과 기한이 얼마인가요? 나눠 내거나 기한을 미룰 수 있나요?",
        "국세징수법(강제징수)",
        ("체납처분", "강제징수", "미납"),
        (
            "Arrears",
            "Tax or public charges not paid on time. Penalties keep growing and assets can be seized; "
            "many grants require a clean record.",
        ),
    ),
    Term(
        "tax.extension",
        "납부기한 연장·분납",
        "tax",
        r"납부 ?기한 ?등의 ?연장|납부 ?기한 ?연장|징수 ?유예|분할 ?납부|분납",
        "사정이 어려울 때 신청해서 내는 날을 미루거나 나눠 내는 제도예요.",
        "재해·질병·사업의 큰 손실 같은 사유가 있을 때 기한 전에 신청해요(보통 기한 3일 전까지). "
        "승인되면 그 기간에는 납부지연가산세가 붙지 않아요.",
        "신청 기한과 필요한 서류가 무엇인가요?",
        "국세징수법 제13조",
        ("징수유예", "분납", "분할납부"),
        (
            "Deadline extension / instalments",
            "On application before the deadline, payment can be postponed or "
            "split for reasons such as disaster, illness or heavy business loss.",
        ),
    ),
    Term(
        "tax.simplified",
        "간이과세자·일반과세자",
        "tax",
        r"간이 ?과세자?|일반 ?과세자?",
        "매출이 적은 개인사업자가 부가가치세를 간단한 방법으로 적게 내도록 한 제도가 간이과세예요. "
        "그 밖의 사업자는 일반과세자예요.",
        "직전 연도 매출(공급대가)이 1억 400만 원에 못 미치는 개인사업자가 대상이에요(업종에 따라 제외). "
        "연 매출이 4,800만 원에 못 미치면 부가가치세 납부가 면제돼요. 대신 매입세액을 돌려받는 데 제한이 있어요.",
        "",
        "부가가치세법 제61조 · 제69조",
        ("간이과세", "일반과세"),
        (
            "Simplified / general taxpayer",
            "Small sole proprietors (prior-year sales under ₩104M) pay VAT by a "
            "simpler, lower method; below ₩48M it is waived. Others are general taxpayers.",
        ),
    ),
    Term(
        "tax.invoice",
        "세금계산서",
        "tax",
        r"전자 ?세금 ?계산서|세금 ?계산서",
        "물건·서비스를 사고팔았다는 것과 그때 붙은 부가가치세를 적은 공식 영수증이에요.",
        "받아 둔 세금계산서가 있어야 살 때 낸 부가가치세(매입세액)를 빼 줘요. "
        "법인과 일정 규모 이상의 개인사업자는 전자로 발급해야 해요.",
        "",
        "부가가치세법 제32조 · 제38조",
        ("전자세금계산서",),
        ("Tax invoice", "The official record of a sale and its VAT. You need it to deduct VAT you paid on purchases."),
    ),
    Term(
        "tax.input_vat",
        "매입세액·매출세액",
        "tax",
        r"매입 ?세액|매출 ?세액",
        "매출세액은 팔 때 받은 부가가치세, 매입세액은 살 때 낸 부가가치세예요. 낼 세금은 매출세액에서 매입세액을 뺀 금액이에요.",
        "세금계산서·카드 영수증 같은 증빙이 있어야 매입세액을 뺄 수 있고, 사업과 관련 없는 지출 등은 빼 주지 않아요.",
        "",
        "부가가치세법 제37조 · 제38조 · 제39조",
        (),
        (
            "Input / output VAT",
            "Output VAT is what you charged on sales; input VAT is what you paid on purchases. You pay the difference.",
        ),
    ),
    Term(
        "tax.base",
        "과세표준",
        "tax",
        r"과세 ?표준|과표",
        "세금을 계산하는 기준이 되는 금액이에요. 여기에 세율을 곱해 세금이 나와요.",
        "소득세는 소득에서 각종 공제를 뺀 금액, 부가가치세는 매출액(공급가액)이 과세표준이에요.",
        "",
        "",
        ("과표",),
        ("Tax base", "The amount the tax rate is applied to."),
    ),
    Term(
        "tax.hometax",
        "홈택스",
        "tax",
        r"홈택스|손택스",
        "국세청의 온라인 창구예요. 세금 신고·납부, 자료 제출, 증명서 발급을 할 수 있어요. 휴대폰 앱은 손택스예요.",
        "고지서의 전자납부번호로 내거나 해명자료를 온라인으로 낼 수 있어요. "
        "문자·메일로 받은 고지는 링크를 누르지 말고 홈택스에 직접 들어가 같은 내역이 있는지 확인하세요.",
        "문자·메일로 받은 고지라면 홈택스에 직접 들어가 확인했나요?",
        "",
        ("손택스",),
        (
            "Hometax",
            "The National Tax Service's online service for filing, paying and submitting documents; "
            "the mobile app is Sontax. Verify notices there rather than through links in messages.",
        ),
    ),
    Term(
        "tax.certificate",
        "납세증명서 (완납증명)",
        "tax",
        r"납세 ?증명서?|완납 ?증명서?",
        "밀린 세금이 없다는 것을 증명하는 서류예요.",
        "지원사업 신청·대출·입찰 등에서 요구해요. 국세는 홈택스, 지방세는 정부24에서 뗄 수 있고 유효기간이 있어요.",
        "",
        "국세징수법(납세증명서)",
        ("완납증명서",),
        ("Tax clearance certificate", "Proof that you owe no overdue tax, often required for grants, loans and bids."),
    ),
    Term(
        "tax.biz_reg",
        "사업자등록",
        "tax",
        r"사업자 ?등록 ?번호|사업자 ?등록증|사업자 ?등록",
        "사업을 시작했다고 세무서에 알리고 번호를 받는 것이에요. 받은 서류가 사업자등록증이에요.",
        "사업을 시작한 날부터 20일 안에 신청해요. 지원사업 공고의 ‘사업자등록을 둔’은 등록증의 주소가 "
        "그 지역에 있어야 한다는 뜻이에요.",
        "",
        "부가가치세법 제8조",
        ("사업자등록증", "사업자등록번호"),
        (
            "Business registration",
            "Registering your business with the tax office (within 20 days of starting) "
            "and receiving a registration number.",
        ),
    ),
    Term(
        "tax.national_local",
        "국세·지방세",
        "tax",
        r"국세(?!청|상담|기본법|징수법)|지방세",
        "국세는 나라(국세청·세무서)가 걷는 세금, 지방세는 시·군·구가 걷는 세금이에요.",
        "부가가치세·소득세는 국세, 재산세·자동차세·주민세는 지방세예요. "
        "묻고 내는 곳이 달라요(국세는 홈택스·126, 지방세는 위택스·시군구청).",
        "",
        "",
        (),
        (
            "National / local tax",
            "National taxes (VAT, income tax) go to the tax office; local taxes "
            "(property, car, resident tax) go to the city or district.",
        ),
    ),
    # ================================================================== 요금·과태료
    Term(
        "bill.fine",
        "과태료",
        "bill",
        r"과태료",
        "법이 정한 의무(신고·등록 등)를 지키지 않았을 때 행정기관이 매기는 돈이에요. 벌금과 달리 형사 처벌이 아니에요.",
        "미리 알리는 통지를 받으면 정해진 기간 안에 의견을 낼 수 있고, 그 기간 안에 스스로 내면 깎아 주는 경우가 "
        "많아요(20% 이내). 부과 통지를 받은 날부터 60일 안에 이의를 제기할 수 있어요.",
        "의견을 낼 수 있는 기한과 깎아 주는 기한이 언제인가요?",
        "질서위반행위규제법 제16조 · 제18조 · 제20조",
        (),
        (
            "Administrative fine",
            "A non-criminal fine for breaking an administrative duty. Paying within the opinion "
            "period is often discounted (up to 20%); you can object within 60 days.",
        ),
    ),
    Term(
        "bill.opinion",
        "의견제출 (사전통지)",
        "bill",
        r"의견 ?제출|사전 ?통지",
        "처분(과태료 등)을 하기 전에 ‘이렇게 하려는데 할 말이 있으면 내라’고 주는 기회예요.",
        "기한 안에 사정과 증거를 내면 처분이 줄거나 없어질 수 있어요. "
        "아무것도 내지 않으면 의견이 없는 것으로 보고 그대로 진행돼요.",
        "의견을 낼 수 있는 기한이 언제까지인가요?",
        "질서위반행위규제법 제16조 · 행정절차법 제21조 · 제27조",
        ("사전통지",),
        (
            "Submission of opinion (prior notice)",
            "A chance to respond before a penalty is finalised. Silence is treated as having no objection.",
        ),
    ),
    Term(
        "bill.discount",
        "자진납부 감경",
        "bill",
        r"자진 ?납부|감경",
        "정해진 기간 안에 스스로 내면 금액을 깎아 주는 것이에요.",
        "과태료는 의견 제출 기한 안에 내면 20%까지 줄여 줄 수 있어요. "
        "다만 내고 나면 그 처분에 대해 다투기 어려워질 수 있으니, 다툴 생각이 있다면 먼저 확인하세요.",
        "깎아 주는 기한과 깎인 금액이 얼마인가요?",
        "질서위반행위규제법 제18조 · 시행령 제5조",
        ("감경",),
        (
            "Voluntary-payment discount",
            "A reduction (up to 20% for administrative fines) for paying within the "
            "opinion period. Paying may make it harder to contest later.",
        ),
    ),
    Term(
        "bill.surcharge",
        "가산금",
        "bill",
        r"중가산금|가산금",
        "과태료·공과금을 기한까지 내지 않았을 때 더 붙는 돈이에요.",
        "과태료는 기한이 지나면 3%가 붙고, 그 뒤로 한 달마다 1.2%씩(최대 60개월) 더 붙어요.",
        "기한이 지나면 얼마가 더 붙나요?",
        "질서위반행위규제법 제24조",
        ("중가산금",),
        (
            "Surcharge",
            "Extra money added when a fine or public charge is paid late — for fines, 3% at once and "
            "1.2% per month after.",
        ),
    ),
    Term(
        "bill.late_fee",
        "연체료",
        "bill",
        r"연체료|연체금|연체 ?이자|지연 ?손해금|지연 ?이자",
        "돈을 늦게 낸 만큼 날짜에 따라 더 내는 돈이에요.",
        "요금 고지서의 ‘납기 후 금액’은 연체료가 더해진 금액이에요. "
        "계약서에 연체이자율이 적혀 있다면 그 숫자를 원문에서 확인하세요.",
        "늦으면 하루(한 달)에 얼마가 붙나요?",
        "",
        ("연체금", "연체이자", "지연손해금"),
        ("Late fee / default interest", "Extra money charged for each day or month you pay late."),
    ),
    Term(
        "bill.suspension",
        "단전·단수 (공급 중단)",
        "bill",
        r"단전|단수|공급 ?중단|공급 ?정지|이용 ?정지",
        "요금을 오래 내지 않으면 전기·수도·가스·통신 공급을 끊는 것이에요.",
        "보통 미리 날짜를 알리는 예고가 와요. 예고된 날짜 전에 내거나, 어려우면 그 기관에 나눠 내기를 문의하세요.",
        "끊는다고 예고한 날짜가 언제인가요?",
        "",
        ("이용정지", "공급중단"),
        (
            "Service suspension",
            "Cutting off electricity, water, gas or telecom after long non-payment. "
            "A dated warning normally comes first.",
        ),
    ),
    Term(
        "bill.payment_no",
        "전자납부번호·가상계좌",
        "bill",
        r"전자 ?납부 ?번호|가상 ?계좌",
        "고지서마다 붙는 납부용 번호(전자납부번호)나 나만의 입금 전용 계좌(가상계좌)예요.",
        "이 번호·계좌로 내면 누구의 어떤 고지인지 자동으로 처리돼요. 문자로 받은 계좌는 고지서 원문이나 "
        "기관 홈페이지의 것과 같은지 확인하세요 — 기관을 사칭한 문자가 흔해요.",
        "계좌·납부번호가 공식 고지서의 것과 같은가요?",
        "",
        ("가상계좌",),
        (
            "E-payment number / virtual account",
            "A payment reference or a dedicated account for this bill. "
            "Verify it against the official notice — fake messages are common.",
        ),
    ),
    # ================================================================== 근로
    Term(
        "labor.contract",
        "근로계약",
        "labor",
        r"표준 ?근로 ?계약서|근로 ?계약서|근로 ?계약",
        "일하는 조건(임금·시간·휴일 등)을 정한 사업주와 근로자의 약속이에요.",
        "임금, 소정근로시간, 휴일, 연차휴가 등은 반드시 글로 적어 근로자에게 한 부 줘야 해요. "
        "주지 않으면 사업주에게 벌금이 나올 수 있어요.",
        "임금·근로시간·휴일·연차가 적혀 있고, 한 부씩 나눠 가졌나요?",
        "근로기준법 제17조(근로조건의 명시)",
        ("근로계약서",),
        (
            "Employment contract",
            "The agreement on pay, hours and days off. These terms must be written down and "
            "a copy given to the worker.",
        ),
    ),
    Term(
        "labor.wage",
        "임금",
        "labor",
        r"임금",
        "일한 대가로 사업주가 주는 모든 돈이에요(월급·시급·수당·상여금 등).",
        "근로계약서에는 임금이 무엇으로 이뤄지는지, 어떻게 계산하고 어떻게 주는지를 적어야 해요.",
        "",
        "근로기준법 제2조 · 제17조",
        ("급여", "월급"),
        ("Wages", "Everything the employer pays for work — salary, hourly pay, allowances, bonuses."),
        _W,
    ),
    Term(
        "labor.payday",
        "임금지급일",
        "labor",
        r"임금 ?지급일|급여일|월급날",
        "임금을 주는 날이에요. 임금은 매달 한 번 이상, 정해진 날에 줘야 해요.",
        "임금은 돈으로, 근로자에게 직접, 전액을, 매달 한 번 이상 정해진 날에 주는 것이 원칙이에요.",
        "",
        "근로기준법 제43조",
        ("급여일",),
        ("Payday", "Wages must be paid at least once a month on a fixed day, in full and directly to the worker."),
    ),
    Term(
        "labor.hours",
        "소정근로시간",
        "labor",
        r"소정 ?근로 ?시간",
        "법이 정한 한도 안에서 일하기로 약속한 시간이에요.",
        "하루 8시간, 한 주 40시간이 한도예요. 이를 넘겨 일하면 연장근로이고, 서로 합의해도 한 주에 12시간까지만 "
        "더 할 수 있어요. 쉬는 시간(휴게시간)은 근로시간에 들어가지 않아요.",
        "하루·한 주에 몇 시간인가요? 주 40시간을 넘지 않나요?",
        "근로기준법 제2조 · 제50조 · 제53조",
        ("근로시간",),
        (
            "Contractual working hours",
            "The hours you agree to work, within the legal limit of 8 a day and 40 a week; "
            "overtime is capped at 12 hours a week.",
        ),
    ),
    Term(
        "labor.break",
        "휴게시간",
        "labor",
        r"휴게 ?시간",
        "일하는 도중에 쉬는 시간이에요. 4시간 일하면 30분 이상, 8시간이면 1시간 이상 줘야 해요.",
        "휴게시간은 근로자가 자유롭게 쓸 수 있어야 하고, 임금은 나오지 않아요. "
        "쉬는 시간이라고 적어 놓고 실제로는 손님을 기다리게 하면 근로시간으로 볼 수 있어요.",
        "휴게시간이 언제, 얼마나인지 적혀 있나요?",
        "근로기준법 제54조",
        (),
        (
            "Break time",
            "Rest during work: at least 30 minutes per 4 hours, 1 hour per 8. It is unpaid but must be free time.",
        ),
    ),
    Term(
        "labor.weekly_holiday",
        "주휴수당",
        "labor",
        r"주휴 ?수당|주휴일|주휴",
        "한 주 동안 정해진 날을 다 일하면, 하루는 쉬면서도 받는 하루치 임금이에요.",
        "한 주에 15시간 이상 일하기로 한 근로자에게 줘야 해요. "
        "시급으로 계약했다면 주휴수당이 따로인지 포함인지 확인해야 해요.",
        "주휴수당이 포함인지 따로인지 적혀 있나요?",
        "근로기준법 제55조 · 제18조",
        ("주휴일", "유급휴일"),
        (
            "Weekly paid holiday allowance",
            "A paid day off each week for workers contracted 15+ hours who work all scheduled days.",
        ),
    ),
    Term(
        "labor.overtime",
        "연장·야간·휴일근로수당",
        "labor",
        r"연장[·ㆍ, ]?야간[·ㆍ, ]?휴일 ?근로 ?수당|연장[·ㆍ, ]?야간[·ㆍ, ]?휴일 ?근로|연장 ?근로 ?수당|야간 ?근로 ?수당|휴일 ?근로 ?수당"
        r"|연장 ?근로|야간 ?근로|휴일 ?근로|가산 ?임금|가산 ?수당|시간 ?외 ?근로|시간 ?외 ?수당",
        "정해진 시간을 넘겨(연장), 밤 10시부터 아침 6시 사이에(야간), 쉬는 날에(휴일) 일하면 더 얹어 받는 돈이에요.",
        "평소 임금의 50% 이상을 더 줘야 해요(휴일에 8시간을 넘긴 부분은 100%). "
        "다만 상시 근로자가 5명 미만인 사업장에는 이 가산 규정이 적용되지 않아요.",
        "가산수당이 따로 계산되나요, 월급에 포함돼 있나요?",
        "근로기준법 제56조 · 제11조",
        ("가산수당", "시간외수당", "연장근로", "야간근로", "휴일근로"),
        (
            "Overtime, night and holiday pay",
            "Extra pay (50% or more) for work beyond contracted hours, at night "
            "(10pm–6am) or on days off. Not mandatory at workplaces with fewer than five workers.",
        ),
    ),
    Term(
        "labor.inclusive",
        "포괄임금",
        "labor",
        r"포괄 ?임금제?|포괄 ?산정|제 ?수당을? ?포함|수당을? ?포함",
        "연장·야간·휴일수당을 따로 계산하지 않고 월급에 미리 포함해 주는 방식이에요.",
        "근로시간을 재기 어려운 일처럼 예외적인 경우에만 인정되는 것이 원칙이에요. 포함된 수당이 몇 시간분인지 "
        "적혀 있지 않거나, 실제로 일한 시간으로 계산한 수당보다 적으면 차액을 줘야 할 수 있어요.",
        "월급에 포함된 연장·야간·휴일수당이 몇 시간분, 얼마인지 적혀 있나요?",
        "근로기준법 제17조 · 제56조",
        ("포괄임금제", "고정 연장수당"),
        (
            "Inclusive wage",
            "Overtime, night and holiday pay folded into the monthly salary. Valid only in limited "
            "cases; if actual hours earn more, the difference may be owed.",
        ),
    ),
    Term(
        "labor.ordinary_wage",
        "통상임금",
        "labor",
        r"통상 ?임금",
        "정해진 일을 하면 정기적으로, 빠짐없이 받기로 한 기본 임금이에요. 여러 수당을 계산하는 기준이에요.",
        "연장·야간·휴일수당과 해고예고수당 등이 통상임금을 기준으로 계산돼요. "
        "어떤 수당이 통상임금에 들어가는지에 따라 금액이 달라져요.",
        "",
        "근로기준법 시행령 제6조",
        (),
        ("Ordinary wage", "The regular base pay used to calculate overtime and similar allowances."),
    ),
    Term(
        "labor.average_wage",
        "평균임금",
        "labor",
        r"평균 ?임금",
        "최근 3개월 동안 받은 임금을 하루치로 평균 낸 금액이에요. 퇴직금을 계산하는 기준이에요.",
        "퇴직금·휴업수당·재해보상금 등을 계산할 때 써요.",
        "",
        "근로기준법 제2조",
        (),
        ("Average wage", "Your pay over the last three months averaged per day — the basis for severance pay."),
    ),
    Term(
        "labor.min_wage",
        "최저임금",
        "labor",
        r"최저 ?임금|최저 ?시급",
        "사업주가 반드시 줘야 하는 가장 낮은 임금이에요. 해마다 새로 정해져요.",
        "이보다 적게 주기로 한 약속은 효력이 없고 최저임금을 주기로 한 것으로 봐요. "
        "월급으로 받는다면 일한 시간으로 나눠 시급으로 바꿔 견주어 봐요.",
        "월급을 시간으로 나눈 금액이 올해 최저임금 이상인가요?",
        "최저임금법 제6조",
        ("최저시급",),
        ("Minimum wage", "The lowest pay allowed by law, set each year. Any agreement below it is void."),
    ),
    Term(
        "labor.probation",
        "수습",
        "labor",
        r"수습 ?기간|수습",
        "정식으로 일하기 전에 일을 익히는 기간이에요.",
        "1년 이상 일하기로 계약한 경우에만, 수습을 시작한 날부터 3개월까지 최저임금의 90%까지 줄 수 있어요"
        "(단순노무직은 줄일 수 없어요). 수습이라도 근로자이므로 근로계약서와 4대보험은 똑같이 적용돼요.",
        "수습 기간과 그동안의 임금이 얼마인가요? 최저임금의 90% 이상인가요?",
        "최저임금법 제5조 제2항 · 시행령 제3조",
        ("수습기간", "시용"),
        (
            "Probation",
            "A trial period. Only under a contract of one year or more may pay be reduced to 90% of the "
            "minimum wage, for up to three months.",
        ),
    ),
    Term(
        "labor.annual_leave",
        "연차유급휴가",
        "labor",
        r"연차 ?유급 ?휴가|연차 ?휴가|연차",
        "쉬면서도 임금을 받는 휴가예요. 1년 동안 80% 이상 출근하면 15일이 생겨요.",
        "일한 지 1년이 안 됐으면 한 달을 다 일할 때마다 1일씩 생겨요. "
        "상시 근로자 5명 미만 사업장과 한 주 15시간 미만으로 일하는 근로자에게는 적용되지 않아요.",
        "연차휴가가 적혀 있나요?",
        "근로기준법 제60조 · 제11조 · 제18조",
        ("연차", "연차휴가"),
        (
            "Paid annual leave",
            "Paid days off: 15 after a year with 80% attendance, or one per full month in the "
            "first year. Not mandatory at workplaces with fewer than five workers.",
        ),
    ),
    Term(
        "labor.severance",
        "퇴직금",
        "labor",
        r"퇴직금|퇴직 ?급여|퇴직 ?연금",
        "1년 이상 일하고 그만둘 때 받는 돈이에요. 일한 1년마다 30일치 평균임금 이상이에요.",
        "한 주에 15시간 이상 일한 근로자가 대상이고, 그만둔 날부터 14일 안에 줘야 해요. "
        "‘퇴직금을 월급에 포함한다’는 약속은 원칙적으로 효력이 없어요.",
        "퇴직금을 월급에 포함한다는 문구가 있나요?",
        "근로자퇴직급여 보장법 제4조 · 제8조 · 제9조",
        ("퇴직급여", "퇴직연금"),
        (
            "Severance pay",
            "Paid when you leave after a year or more: at least 30 days' average wage per year worked, within 14 days.",
        ),
    ),
    Term(
        "labor.dismissal",
        "해고 (해고예고)",
        "labor",
        r"해고 ?예고 ?수당|해고 ?예고|해고",
        "사업주가 근로자를 그만두게 하는 것이에요. 적어도 30일 전에 미리 알려야 해요.",
        "30일 전에 알리지 않으면 30일치 이상의 통상임금(해고예고수당)을 줘야 해요(일한 지 3개월이 안 된 경우 등은 예외). "
        "해고의 이유와 시기는 글로 알려야 효력이 있고, 부당하다고 생각하면 3개월 안에 노동위원회에 구제를 신청할 수 "
        "있어요(상시 근로자 5명 이상 사업장).",
        "해고의 이유와 절차가 어떻게 적혀 있나요?",
        "근로기준법 제23조 · 제26조 · 제27조 · 제28조",
        ("해고예고", "해고예고수당"),
        (
            "Dismissal (advance notice)",
            "Ending employment by the employer. At least 30 days' notice or 30 days' "
            "pay is required, and the reason must be given in writing.",
        ),
    ),
    Term(
        "labor.insurances",
        "4대보험",
        "labor",
        r"4대 ?보험|사대 ?보험|국민연금|건강보험|고용보험|산재보험",
        "국민연금·건강보험·고용보험·산재보험을 묶어 부르는 말이에요.",
        "직원을 뽑으면 사업주가 가입 신고를 해야 해요. 국민연금·고용보험·산재보험은 입사한 달의 다음 달 15일까지, "
        "건강보험은 입사한 날부터 14일 안에 신고해요. ‘4대보험에 들지 않기로 한다’는 약속은 효력이 없어요.",
        "4대보험 가입 신고 기한이 언제인가요?",
        "국민연금법 제21조 · 국민건강보험법 제8조 · 고용보험법 제15조",
        ("국민연금", "건강보험", "고용보험", "산재보험"),
        (
            "Four social insurances",
            "National pension, health, employment and industrial-accident insurance. "
            "The employer must enrol a new worker, mostly by the 15th of the following month.",
        ),
    ),
    Term(
        "labor.payslip",
        "임금명세서",
        "labor",
        r"임금 ?명세서|급여 ?명세서",
        "임금을 줄 때마다 금액과 계산 방법, 뗀 항목을 적어 주는 서류예요.",
        "모든 사업장에서 근로자에게 줘야 해요(종이·문자·메신저·이메일도 돼요). 주지 않으면 과태료가 나올 수 있어요.",
        "",
        "근로기준법 제48조 제2항",
        ("급여명세서",),
        (
            "Payslip",
            "A statement of pay, how it was calculated and what was deducted — required with every wage payment.",
        ),
    ),
    Term(
        "labor.fixed_term",
        "기간제 (계약기간)",
        "labor",
        r"기간제|근로 ?계약 ?기간|계약 ?기간",
        "근로계약에 끝나는 날을 정해 둔 것이에요.",
        "기간제 근로자는 2년까지 쓸 수 있고, 2년을 넘겨 계속 일하면 기간의 정함이 없는 근로자로 봐요(예외 있음). "
        "기간이 끝나면 해고가 아니라 계약 만료로 끝나는 것이 원칙이에요.",
        "계약이 시작하는 날과 끝나는 날이 적혀 있나요?",
        "기간제 및 단시간근로자 보호 등에 관한 법률 제4조",
        ("계약직",),
        (
            "Fixed-term contract",
            "A job with an end date. Beyond two years of continued work, the worker is generally treated as permanent.",
        ),
        _W,
    ),
    Term(
        "labor.part_time",
        "단시간근로자",
        "labor",
        r"단시간 ?근로자?|초단시간",
        "같은 일을 하는 다른 근로자보다 한 주에 일하는 시간이 짧은 근로자예요(아르바이트 등).",
        "근로조건은 일한 시간에 비례해 정해요. 한 주에 15시간 미만으로 일하면(초단시간) 주휴수당·연차휴가·퇴직금이 "
        "적용되지 않아요. 일하는 날과 날마다의 근로시간을 계약서에 적어야 해요.",
        "일하는 요일과 날마다의 시간이 적혀 있나요?",
        "근로기준법 제2조 · 제18조 · 기간제 및 단시간근로자 보호 등에 관한 법률 제17조",
        ("아르바이트", "초단시간"),
        (
            "Part-time worker",
            "Someone working fewer weekly hours than regular staff. Under 15 hours a week, weekly "
            "holiday pay, annual leave and severance do not apply.",
        ),
    ),
    Term(
        "labor.non_compete",
        "경업금지·비밀유지",
        "labor",
        r"경업 ?금지|겸업 ?금지|전직 ?금지|비밀 ?유지",
        "그만둔 뒤 일정 기간 경쟁 회사에서 일하거나 같은 사업을 하지 않겠다는 약속(경업금지), "
        "일하며 알게 된 것을 밖에 말하지 않겠다는 약속(비밀유지)이에요.",
        "경업금지는 기간·지역·대상 업무가 지나치게 넓으면 효력이 인정되지 않을 수 있어요. "
        "무엇을, 얼마 동안 금지하는지 원문에서 확인하세요.",
        "금지 기간·범위와 어겼을 때의 책임이 어떻게 적혀 있나요?",
        "",
        ("겸업금지", "전직금지"),
        (
            "Non-compete / confidentiality",
            "Promises not to work for competitors after leaving, or not to disclose "
            "what you learned. Overly broad non-competes may be unenforceable.",
        ),
    ),
    # ================================================================== 지원사업
    Term(
        "grant.small_biz",
        "소상공인",
        "grant",
        r"소상공인",
        "직원 수가 적은 작은 사업자를 법으로 정한 이름이에요.",
        "상시 근로자가 5명 미만(제조·건설·운수·광업은 10명 미만)이고, 업종별 매출 기준에 들어야 해요. "
        "공고마다 확인하는 서류(소상공인확인서 등)가 달라요.",
        "우리 가게가 업종·직원 수·매출 기준에 들어가나요?",
        "소상공인기본법 제2조 · 시행령 제3조",
        (),
        (
            "Micro-enterprise (sosanggongin)",
            "A legally defined small business: fewer than 5 regular workers "
            "(10 in manufacturing, construction, transport, mining) and within a sales ceiling.",
        ),
    ),
    Term(
        "grant.headcount",
        "상시근로자",
        "grant",
        r"상시 ?근로자 ?수|상시 ?근로자|상시 ?종업원",
        "평소에 계속 고용하고 있는 근로자의 수예요.",
        "대표자 본인은 넣지 않고, 일용직·단시간 근로자를 넣는지와 세는 기간은 제도마다 달라요. "
        "‘5인 미만’은 4명까지, ‘5인 이하’는 5명까지예요.",
        "‘미만’인가요 ‘이하’인가요? 기준이 되는 날이 언제인가요?",
        "",
        ("상시종업원",),
        (
            "Regular workers (headcount)",
            "The number of workers you ordinarily employ. "
            "Note '미만' means fewer than, '이하' means that number or fewer.",
        ),
    ),
    Term(
        "grant.period",
        "신청기간",
        "grant",
        r"신청 ?기간|접수 ?기간|모집 ?기간|접수 ?마감|신청 ?마감",
        "신청을 받는 기간이에요. 끝나는 날의 그 시각까지 접수가 끝나야 해요.",
        "‘18:00까지’처럼 시각이 적혀 있으면 그 시각이 마감이에요. ‘예산 소진 시 조기 마감’이 있으면 기간 안이어도 "
        "먼저 끝날 수 있어요. 우편은 도착한 날 기준인지 보낸 날 기준인지 확인하세요.",
        "마감 날짜와 시각이 언제인가요? 먼저 끝나는 조건이 있나요?",
        "",
        ("접수기간", "모집기간"),
        (
            "Application period",
            "When applications are accepted. A stated time is the cut-off, and 'early closing "
            "when the budget runs out' can end it sooner.",
        ),
    ),
    Term(
        "grant.early_close",
        "조기 마감 (예산 소진)",
        "grant",
        r"조기 ?마감|예산 ?소진|선착순",
        "정해진 기간이 남아 있어도 예산이 다 쓰이면 먼저 끝난다는 뜻이에요.",
        "이런 문구가 있으면 마감일보다 시작일이 중요해요. 시작하는 날에 맞춰 준비하세요.",
        "신청이 시작되는 날이 언제인가요?",
        "",
        ("선착순",),
        (
            "Early closing",
            "Applications may end before the deadline once the budget is used up — the opening day matters more.",
        ),
    ),
    Term(
        "grant.exclusion",
        "제외대상",
        "grant",
        r"제외 ?대상|지원 ?제외|신청 ?제외|참여 ?제한",
        "조건에 맞아도 지원을 받을 수 없는 경우를 적어 둔 것이에요.",
        "세금 체납, 휴업·폐업, 제한 업종, 같은 사업을 이미 지원받은 경우 등이 흔해요. "
        "하나라도 해당하면 뽑힌 뒤에도 취소되거나 지원금을 돌려줘야 할 수 있어요.",
        "제외대상을 한 줄씩 확인했나요?",
        "",
        ("지원 제외",),
        (
            "Exclusions",
            "Cases that cannot receive support even if otherwise eligible — tax arrears, closed "
            "businesses, prior recipients and so on.",
        ),
    ),
    Term(
        "grant.clawback",
        "환수",
        "grant",
        r"환수",
        "이미 준 지원금을 다시 돌려받는 것이에요.",
        "거짓으로 신청했거나, 정해진 용도 밖에 썼거나, 일정 기간 안에 폐업·이전하면 환수될 수 있어요. "
        "어떤 경우에 얼마를 돌려줘야 하는지 확인하세요.",
        "어떤 경우에 지원금을 돌려줘야 하나요? 지켜야 하는 기간이 얼마인가요?",
        "보조금 관리에 관한 법률 제33조",
        ("반환",),
        (
            "Clawback (recovery)",
            "Taking support money back — for false applications, misuse, or closing or relocating within a set period.",
        ),
    ),
    Term(
        "grant.self_pay",
        "자부담",
        "grant",
        r"자부담|자기 ?부담금?",
        "지원금 말고 내가 직접 내야 하는 몫이에요.",
        "‘비용의 80% 지원’이면 나머지 20%가 자부담이에요. 부가가치세는 지원에서 빼는 경우가 많아 그만큼 더 내게 돼요.",
        "내가 내야 하는 금액이 모두 얼마인가요(부가가치세 포함)?",
        "",
        ("자기부담금",),
        (
            "Self-funded share",
            "The part you pay yourself. If 80% is supported, the other 20% — often plus VAT — is yours.",
        ),
    ),
    Term(
        "grant.settlement",
        "정산",
        "grant",
        r"정산",
        "지원금을 어디에 얼마 썼는지 증빙으로 보고하고, 남거나 잘못 쓴 돈을 돌려주는 절차예요.",
        "세금계산서·이체 확인증 같은 증빙이 없으면 인정되지 않아요. "
        "돈을 쓰는 방법(전용 카드·계좌)과 기한이 정해져 있는지 확인하세요.",
        "정산 기한과 필요한 증빙이 무엇인가요?",
        "",
        (),
        (
            "Settlement (expense report)",
            "Reporting how the money was spent with receipts, and returning anything unspent or disallowed.",
        ),
        _G,
    ),
    Term(
        "grant.bonus",
        "가점·우대",
        "grant",
        r"가점|우대",
        "심사할 때 점수를 더 주거나 먼저 뽑아 주는 조건이에요.",
        "해당하는 조건이 있으면 증빙 서류를 함께 내야 인정돼요.",
        "",
        "",
        (),
        ("Bonus points / preference", "Conditions that add points or priority in screening; you must attach proof."),
        _G,
    ),
    Term(
        "grant.duplicate",
        "중복지원",
        "grant",
        r"중복 ?지원|중복 ?수혜|동일 ?사업 ?지원",
        "같거나 비슷한 지원을 두 번 받는 것이에요. 대부분 금지돼요.",
        "다른 기관의 비슷한 사업을 받았는지도 확인하는 경우가 있어요. "
        "‘최근 몇 년 이내 지원받은 업체 제외’ 같은 문구의 기간을 확인하세요.",
        "",
        "",
        ("중복수혜",),
        ("Duplicate support", "Receiving the same or similar support twice — usually prohibited."),
    ),
    Term(
        "grant.closure",
        "휴업·폐업",
        "grant",
        r"휴업|폐업",
        "휴업은 사업을 잠시 쉬는 것, 폐업은 사업을 그만두고 사업자등록을 없애는 것이에요.",
        "지원사업은 보통 영업 중인 업체만 대상이고, 지원받은 뒤 일정 기간 안에 폐업하면 지원금을 돌려줘야 할 수 있어요. "
        "폐업하면 폐업한 달의 다음 달 25일까지 부가가치세를 신고해야 해요.",
        "",
        "부가가치세법 제8조 · 제49조",
        (),
        (
            "Suspension / closure of business",
            "Pausing or ending the business. Grants usually require an operating "
            "business, and closing soon after may trigger repayment.",
        ),
    ),
    # ================================================================== 공통
    Term(
        "common.termination",
        "해지",
        "common",
        r"해지",
        "이어 오던 계약을 앞으로는 끝내는 것이에요.",
        "해지하면 그때부터 계약이 끝나고, 그 전까지의 일(이미 낸 월세 등)은 그대로 남아요. "
        "누가, 어떤 경우에, 며칠 전에 알려야 해지할 수 있는지를 원문에서 확인하세요.",
        "어떤 경우에 해지할 수 있고, 중간에 해지하면 누가 무엇을 부담하나요?",
        "민법 제543조 · 제550조",
        ("중도해지",),
        (
            "Termination",
            "Ending an ongoing contract from now on. Check who may terminate, in which cases, "
            "and with how much notice.",
        ),
    ),
    Term(
        "common.rescission",
        "해제",
        "common",
        r"계약의 ?해제|계약을 ?해제|계약 ?해제|해제권|해약",
        "계약을 처음부터 없었던 것으로 되돌리는 것이에요.",
        "해제하면 서로 받은 것을 돌려줘야 해요. "
        "계약금만 낸 단계에서는 계약금을 포기하거나 두 배로 돌려주고 해제할 수 있어요.",
        "",
        "민법 제543조 · 제548조 · 제565조",
        ("해약",),
        ("Rescission (cancellation)", "Undoing a contract as if it never existed; each side returns what it received."),
    ),
    Term(
        "common.arrears",
        "연체",
        "common",
        r"연체",
        "정해진 날까지 내야 할 돈을 내지 못해 밀린 것이에요.",
        "연체하면 연체료나 가산금이 붙을 수 있고, 계약에 따라서는 해지할 수 있는 사유가 돼요. "
        "주택 월세는 밀린 금액이 두 달치에 이르러야 집주인이 해지할 수 있어요.",
        "연체하면 어떻게 된다고 적혀 있나요?",
        "민법 제640조(주택 임대차의 경우)",
        ("미납",),
        (
            "Arrears (late payment)",
            "Money not paid by its due date. It can add late fees and, depending on the "
            "contract, be grounds for termination.",
        ),
    ),
    Term(
        "common.penalty",
        "위약금",
        "common",
        r"위약금|위약벌",
        "약속을 어겼을 때 내기로 미리 정해 둔 돈이에요.",
        "금액이 지나치게 크면 법원이 줄일 수 있어요. 근로계약에서는 ‘그만두면 얼마를 낸다’는 식으로 "
        "위약금을 미리 정하는 것 자체가 금지돼 있어요.",
        "어떤 경우에 얼마를 내야 하는지 적혀 있나요?",
        "민법 제398조 · 근로기준법 제20조",
        ("위약벌",),
        (
            "Penalty (liquidated damages)",
            "A sum agreed in advance for breaking the contract. Courts can reduce an "
            "excessive amount; in employment contracts such a clause is prohibited.",
        ),
    ),
    Term(
        "common.damages",
        "손해배상",
        "common",
        r"손해 ?배상",
        "잘못으로 상대에게 입힌 손해를 돈으로 물어 주는 것이에요.",
        "누가 어떤 경우에 얼마까지 책임지는지가 중요해요. ‘일체의 손해’처럼 범위가 넓은 문구는 원문 그대로 확인하세요.",
        "누가, 어떤 경우에, 얼마까지 책임지나요?",
        "민법 제390조 · 제393조",
        ("배상",),
        (
            "Damages (compensation)",
            "Paying money for loss you caused. Check who is liable, in which cases and up to how much.",
        ),
    ),
    Term(
        "common.exemption",
        "면책",
        "common",
        r"면책|책임을 ?지지 ?않|책임을 ?지지 ?아니",
        "문제가 생겨도 책임을 지지 않는다는 뜻이에요.",
        "한쪽의 책임을 통째로 없애는 문구는 그대로 다 인정되지 않는 경우도 있지만, 다툼이 생겼을 때 내가 증명할 것이 "
        "늘어나요. 누수·화재·도난처럼 큰일이 들어 있는지 보세요.",
        "누가 무엇에 대해 책임지지 않는다고 적혀 있나요?",
        "",
        (),
        (
            "Exemption from liability",
            "A statement that someone is not responsible if something goes wrong. Check which events it covers.",
        ),
    ),
    Term(
        "common.deduction",
        "공제",
        "common",
        r"공제",
        "돈에서 일정 금액을 빼는 것이에요.",
        "보증금에서 수리비를 공제한다면 돌려받는 돈이 줄고, 세금에서 공제받는다면 낼 세금이 줄어요. "
        "무엇을, 얼마나, 어떤 근거로 빼는지 확인하세요.",
        "무엇을 얼마나 빼는지, 근거(영수증·견적)를 받기로 했나요?",
        "",
        ("차감",),
        (
            "Deduction",
            "Subtracting an amount. Deducting repair costs from a deposit lowers what you get back; "
            "a tax deduction lowers what you owe.",
        ),
    ),
    Term(
        "common.proxy",
        "대리인·위임장",
        "common",
        r"대리인|위임장|대리권",
        "본인을 대신해 계약하는 사람이 대리인, 대신할 권한을 맡겼다는 서류가 위임장이에요.",
        "집주인이 아닌 사람과 계약할 때는 위임장과 인감증명서를 확인하고, 될 수 있으면 집주인 본인과 통화해 확인하세요. "
        "돈은 집주인 본인 이름의 계좌로 보내는 것이 안전해요.",
        "위임장과 인감증명서를 받았나요? 돈을 보내는 계좌가 본인 이름인가요?",
        "민법 제114조 · 제130조",
        ("위임장", "대리권"),
        (
            "Agent / power of attorney",
            "Someone signing on another's behalf, and the paper proving that authority. "
            "Verify it and pay only into the principal's own account.",
        ),
    ),
    Term(
        "common.seal",
        "인감증명서",
        "common",
        r"인감 ?증명서?|인감 ?도장",
        "도장이 본인의 등록된 도장(인감)이 맞다고 관공서가 확인해 주는 서류예요.",
        "대리 계약·보증·큰 금액의 거래에서 본인의 뜻이 맞는지 확인하려고 받아요. 발급일과 용도 칸을 확인하세요.",
        "",
        "",
        ("인감",),
        (
            "Seal certificate",
            "An official certificate that a seal is the person's registered one — used to confirm "
            "consent in proxy or large transactions.",
        ),
    ),
    Term(
        "common.certified_mail",
        "내용증명",
        "common",
        r"내용 ?증명",
        "‘이런 내용의 편지를 이 날짜에 보냈다’는 것을 우체국이 증명해 주는 우편이에요.",
        "갱신 거절, 해지 통보, 보증금 반환 요청처럼 ‘알렸다’는 사실과 날짜가 중요한 때에 써요. "
        "그 자체로 강제하는 힘은 없고 증거로 쓰여요.",
        "",
        "",
        (),
        (
            "Certified-content mail",
            "Post-office mail that proves what you sent and when — used when the fact and date of notice matter.",
        ),
    ),
    Term(
        "common.joint_guarantee",
        "연대보증",
        "common",
        r"연대 ?보증인?",
        "빚진 사람이 못 갚으면 대신 갚겠다는 약속인데, ‘연대’가 붙으면 빚진 사람과 똑같이 바로 갚을 책임을 져요.",
        "돈을 빌려준 쪽은 빚진 사람에게 먼저 청구하지 않고 연대보증인에게 바로 전액을 청구할 수 있어요. "
        "서명하기 전에 금액의 한도와 기간을 꼭 확인하세요.",
        "보증하는 금액의 한도와 기간이 적혀 있나요?",
        "민법 제428조 · 제437조",
        ("연대보증인",),
        (
            "Joint guarantee",
            "A promise to pay another's debt. A joint guarantor can be asked for the full amount "
            "directly, without the creditor chasing the debtor first.",
        ),
    ),
    Term(
        "common.submission",
        "제출기한·제출서류",
        "common",
        r"제출 ?기한|제출 ?서류|구비 ?서류",
        "언제까지(제출기한) 무엇을(제출서류) 내야 하는지예요.",
        "서류가 하나라도 빠지면 접수되지 않거나 불리하게 처리될 수 있어요. "
        "사본으로 되는지, 발급일 제한(예: 최근 1개월 이내)이 있는지 확인하세요.",
        "기한이 언제이고 빠진 서류가 없나요?",
        "",
        ("구비서류",),
        ("Documents and deadline for submission", "What to hand in and by when. A missing paper can mean rejection."),
    ),
    Term(
        "common.business_day",
        "영업일",
        "common",
        r"영업일",
        "토요일·일요일·공휴일을 뺀, 기관이나 회사가 일하는 날이에요.",
        "‘5영업일 이내’는 주말과 공휴일을 세지 않아요. 달력 날짜로 세는 ‘5일 이내’와 다르니 구분하세요.",
        "",
        "",
        ("근무일",),
        ("Business day", "A day the office works — weekends and public holidays are not counted."),
    ),
    Term(
        "common.bounds",
        "미만·이하·초과·이상",
        "common",
        r"(?:원|인|명|세|일|년|개월|시간|%|회|배|건|㎡) ?(?:미만|이하|초과|이상)",
        "‘미만’과 ‘초과’는 그 숫자를 넣지 않고, ‘이하’와 ‘이상’은 그 숫자를 넣어요.",
        "‘5인 미만’은 4명까지, ‘5인 이하’는 5명까지예요. ‘3억 원 이하’는 정확히 3억 원도 돼요. "
        "한 글자 차이로 대상이 갈려요.",
        "기준 숫자에 내가 딱 걸리지 않나요? 원문의 글자 그대로 확인하세요.",
        "",
        ("미만", "이하", "초과", "이상"),
        (
            "Under / at most / over / at least",
            "'미만' (under) and '초과' (over) exclude the number itself; "
            "'이하' (at most) and '이상' (at least) include it.",
        ),
    ),
    Term(
        "common.parties",
        "갑·을",
        "common",
        r'["“]갑["”]|["“]을["”]|갑과 ?을|\(갑\)|\(을\)',
        "계약서에서 두 당사자를 짧게 부르는 이름이에요.",
        "계약서 첫머리에 누가 갑이고 누가 을인지 정해 둬요. 헷갈리면 조항을 읽을 때 이름으로 바꿔 읽어 보세요.",
        "누가 갑이고 누가 을인가요?",
        "",
        (),
        ("Party A / Party B", "Short labels for the two parties to a contract, defined at its start."),
    ),
    Term(
        "common.sign",
        "서명·날인",
        "common",
        r"기명 ?날인|서명 ?날인|날인",
        "이름을 쓰고 도장을 찍는 것이에요. 서명이나 날인을 하면 내용에 동의했다는 뜻이 돼요.",
        "빈칸이 남아 있거나 읽지 않은 쪽이 있으면 서명·날인하지 마세요. "
        "쪽과 쪽 사이에 걸쳐 찍는 도장(간인)은 쪽을 바꿔 끼우지 못하게 하려는 것이에요.",
        "빈칸 없이 다 읽고 서명하나요? 한 부를 받았나요?",
        "",
        ("기명날인", "간인"),
        (
            "Signature and seal",
            "Signing or stamping means you agree to the content. Do not sign with blanks left or pages unread.",
        ),
    ),
    Term(
        "common.notarized",
        "공증 (공정증서)",
        "common",
        r"공정 ?증서|공증",
        "공증인이 문서의 내용과 서명이 진짜임을 확인해 주는 것이에요.",
        "‘돈을 갚지 않으면 바로 강제집행을 받겠다’는 문구가 들어간 공정증서는 재판 없이도 재산을 압류하는 데 쓰일 수 있어요.",
        "강제집행을 받아들인다는 문구가 들어 있나요?",
        "민사집행법 제56조",
        ("공정증서",),
        (
            "Notarisation (notarial deed)",
            "A notary certifies the document. A deed that accepts immediate "
            "enforcement can be used to seize assets without a trial.",
        ),
    ),
)

BY_CODE = {t.code: t for t in TERMS}
_RX = tuple(re.compile(t.pattern) for t in TERMS)


def _seg_at(segs: list[T.Seg], start: int, end: int) -> T.Seg | None:
    for s in segs:
        if s.start <= start and end <= s.end:
            return s
        if s.start > start:
            break
    return None


def find(text: str, segs: list[T.Seg], doc_type: str = "") -> list[Hit]:
    """서류에 나온 사전 용어. 겹치면 먼저 시작하는 것, 같이 시작하면 긴 것을 고른다 — '근저당권' 안의 '저당권'은 세지 않는다.

    결과는 처음 나온 자리 순. 한 번도 안 나온 용어는 넣지 않는다 (원문에 없는 것은 말하지 않는다).
    """
    cands: list[tuple[int, int, int]] = []
    for i, t in enumerate(TERMS):
        if t.docs and doc_type not in t.docs:
            continue
        for m in _RX[i].finditer(text):
            if m.end() > m.start():
                cands.append((m.start(), m.end(), i))
    cands.sort(key=lambda c: (c[0], c[0] - c[1], c[2]))
    taken = 0
    spans: dict[int, list[tuple[int, int]]] = {}
    for s, e, i in cands:
        if s < taken:
            continue
        taken = e
        spans.setdefault(i, []).append((s, e))
    hits: list[Hit] = []
    for i, found in spans.items():
        s, e = found[0]
        seg = _seg_at(segs, s, e)
        marks = (
            tuple((a - seg.start, b - seg.start) for a, b in found if seg.start <= a and b <= seg.end) if seg else ()
        )
        hits.append(Hit(TERMS[i], len(found), s, e, seg, marks, tuple(found)))
    hits.sort(key=lambda h: (h.start, h.term.code))
    return hits


def render(t: Term, lang: str, level: str) -> tuple[str, str, str]:
    """(보여 줄 이름, 설명, 확인할 것) — 한국어는 수준별, 그 밖의 언어는 영어 문안."""
    if lang == "ko" or not t.en[0]:
        return t.term, (t.easy if level == "easy" or not t.detail else f"{t.easy} {t.detail}"), t.check
    return t.en[0], t.en[1], ""


def search(query: str, limit: int = 20) -> list[Term]:
    """사전에서 찾기: 표제어 → 다른 이름 → 영어 이름 → 뜻풀이 순으로 걸린 것. 없으면 빈 목록(뜻을 지어내지 않는다)."""
    q = "".join(query.split()).lower()
    if not q:
        return []
    ranked: list[tuple[int, int, Term]] = []
    for i, t in enumerate(TERMS):
        name = "".join(t.term.split()).lower()
        names = [name, *("".join(a.split()).lower() for a in t.aliases)]
        if name == q:
            rank = 0
        elif q in names:
            rank = 1
        elif name.startswith(q):
            rank = 2
        elif any(q in n for n in names):
            rank = 3
        elif q in "".join(t.en[0].split()).lower():
            rank = 4
        elif q in "".join((t.easy + t.detail).split()).lower():
            rank = 5
        else:
            continue
        ranked.append((rank, i, t))
    ranked.sort(key=lambda r: (r[0], r[1]))
    return [t for _, _, t in ranked[:limit]]
