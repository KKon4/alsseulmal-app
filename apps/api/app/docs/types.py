"""문서 유형 템플릿 (BMC 공유 엔진 '문서 유형 템플릿'): 7종 + 모름. 낱말 점수로 판별한다 — LLM 없이."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DocType:
    code: str
    label: str
    en: str
    segment: str  # 'A' 임차인 · 'B' 사업주 · 'AB'
    strong: tuple[str, ...]  # 문서 앞부분(제목)에 있으면 거의 확정
    words: tuple[tuple[str, float], ...]  # (정규식, 가중치)
    checklist: tuple[str, ...]  # 서명·납부 전에 볼 것 (유형 공통)


TYPES: tuple[DocType, ...] = (
    DocType(
        "lease",
        "임대차계약서",
        "Lease contract",
        "A",
        (r"임대차\s*(표준)?\s*계약서", r"전세\s*계약서", r"월세\s*계약서", r"부동산\s*임대차"),
        (
            (r"임대인", 2),
            (r"임차인", 2),
            (r"보증금", 1.5),
            (r"차임|월세", 1),
            (r"특약", 1.5),
            (r"잔금", 1),
            (r"임차주택|임대차기간|임대할 부분", 2),
            (r"전입신고|확정일자|원상\s*복구", 1),
        ),
        (
            "임대인이 등기부의 소유자와 같은 사람인지(대리인이면 위임장·인감증명서)",
            "보증금을 보내는 계좌의 예금주가 임대인 본인인지",
            "잔금 날 등기부를 다시 떼어 새 근저당·압류가 없는지",
            "특약은 한 줄씩 원문 그대로 읽기 — 쉼표·'및'·'또는' 하나로 뜻이 달라져요",
        ),
    ),
    DocType(
        "registry",
        "등기부등본",
        "Property registry (certified copy)",
        "A",
        (r"등기사항\s*전부\s*증명서", r"등기부\s*등본", r"등기사항\s*일부\s*증명서"),
        (
            (r"갑\s*구", 2),
            (r"을\s*구", 2),
            (r"표\s*제\s*부", 2),
            (r"근저당권", 1.5),
            (r"소유권\s*(이전|보존)", 1.5),
            (r"순위번호|등기원인|접수", 1),
            (r"채권최고액", 1.5),
            (r"열람일시|발행일", 1),
        ),
        (
            "갑구의 마지막 소유자 이름이 계약서의 임대인과 같은지",
            "을구에 지워지지 않은 근저당이 있으면 채권최고액 합계와 내 보증금을 더해 집값과 견주기",
            "열람(발급) 날짜가 오래됐으면 계약 날·잔금 날에 다시 떼기",
        ),
    ),
    DocType(
        "tax_notice",
        "세금 고지서·납부서",
        "Tax bill / payment notice",
        "B",
        (r"납\s*부\s*고\s*지\s*서", r"납\s*세\s*고\s*지\s*서", r"납\s*부\s*서", r"고\s*지\s*서\s*겸\s*영\s*수\s*증"),
        (
            (r"세목", 2),
            (r"부가가치세|종합소득세|원천세|법인세|지방소득세", 1.5),
            (r"납부\s*기한", 2),
            (r"전자납부번호", 2),
            (r"가산세|가산금", 1),
            (r"세무서장|국세|귀속", 1),
            (r"납부할\s*세액|고지세액", 1.5),
        ),
        (
            "세목과 귀속 기간이 내 사업과 맞는지",
            "납부기한과 금액을 원문 그대로 확인",
            "금액이 이상하면 납부 전에 세무서(국세상담 126)에 먼저 묻기",
        ),
    ),
    DocType(
        "official_letter",
        "공문 (소명·안내·통지)",
        "Official letter (request / notice)",
        "B",
        (
            r"해명\s*(자료)?\s*(제출)?\s*안내",
            r"소명\s*(자료)?\s*(제출)?\s*(요청|안내|요구)",
            r"사전\s*통지",
            r"시정\s*(지시|명령)",
        ),
        (
            (r"수신", 1.5),
            (r"제목", 1),
            (r"문서번호|시행", 1.5),
            (r"귀하", 1.5),
            (r"소명|해명", 2),
            (r"제출\s*기한|회신\s*기한|의견\s*제출", 2),
            (r"과세자료|과태료|세무서|노동청|구청", 1),
            (r"담당자|직인", 1),
        ),
        (
            "보낸 기관과 담당 부서·전화번호가 실제 기관의 것인지(문자·링크로 온 것은 대표번호로 확인)",
            "무엇을, 언제까지, 어떤 방법으로 내라는지 원문 그대로 확인",
            "답하지 않으면 어떻게 되는지 적힌 문장 찾기",
        ),
    ),
    DocType(
        "labor_contract",
        "근로계약서",
        "Employment contract",
        "B",
        (r"(표준)?\s*근로\s*계약서", r"고용\s*계약서"),
        (
            (r"근로자", 2),
            (r"사업주|사용자", 1.5),
            (r"근로\s*개시일|근로계약기간", 2),
            (r"소정\s*근로시간", 2),
            (r"임금|시급|월급", 1.5),
            (r"휴게|주휴|연차", 1),
            (r"근로기준법", 1),
            (r"수습", 1),
        ),
        (
            "임금(구성 항목·계산·지급 방법), 소정근로시간, 휴일, 연차휴가가 글로 적혀 있는지",
            "서명한 계약서를 한 부씩 나눠 가졌는지",
            "입사일 기준 4대보험 취득신고 기한",
        ),
    ),
    DocType(
        "grant_notice",
        "지원사업 공고",
        "Support program announcement",
        "B",
        (r"지원\s*사업\s*(모집)?\s*공고", r"모집\s*공고", r"사업\s*공고"),
        (
            (r"지원\s*대상", 2),
            (r"제외\s*대상|지원\s*제외", 2),
            (r"신청\s*기간|접수\s*기간", 2),
            (r"지원\s*내용|지원\s*금액", 1.5),
            (r"제출\s*서류", 1.5),
            (r"소상공인|중소기업", 1),
            (r"공고", 1),
            (r"선정|심사", 1),
        ),
        (
            "지원 대상의 숫자 조건('이상·이하·미만·초과')을 원문 그대로 확인",
            "제외 대상에 하나라도 해당하는지",
            "마감 날짜와 시각, 예산 소진 시 조기 마감 여부",
        ),
    ),
    DocType(
        "bill",
        "요금·과태료 고지서",
        "Bill / fine notice",
        "AB",
        (r"청구서", r"관리비\s*고지서", r"과태료\s*(부과)?\s*고지서", r"요금\s*고지서"),
        (
            (r"납부\s*기한|납기", 2),
            (r"청구\s*금액|납부\s*금액|합계", 1.5),
            (r"연체료|가산금", 1.5),
            (r"고지서|청구서", 1.5),
            (r"관리비|과태료|요금", 1.5),
            (r"자동이체|가상계좌", 1),
        ),
        ("납부기한과 금액을 원문 그대로 확인", "기한을 넘기면 붙는 연체료·가산금"),
    ),
)
BY_CODE = {t.code: t for t in TYPES}
UNKNOWN = DocType(
    "unknown",
    "기타 문서",
    "Other document",
    "AB",
    (),
    (),
    ("날짜와 금액을 원문 그대로 확인", "모르는 부분은 보낸 곳에 직접 묻기"),
)


def get(code: str | None) -> DocType:
    return BY_CODE.get(code or "", UNKNOWN)


@dataclass(frozen=True)
class TypeGuess:
    code: str
    confidence: float
    candidates: tuple[tuple[str, float], ...]  # 점수 높은 순 (code, 점수)


def classify(text: str) -> TypeGuess:
    head = text[:300]
    scores: list[tuple[str, float]] = []
    for t in TYPES:
        sc = 0.0
        for rx in t.strong:
            if re.search(rx, head):
                sc += 8
                break
            if re.search(rx, text):
                sc += 3
                break
        for rx, w in t.words:
            sc += w * min(3, len(re.findall(rx, text)))
        scores.append((t.code, sc))
    scores.sort(key=lambda x: -x[1])
    top, second = scores[0], scores[1]
    if top[1] < 4:
        return TypeGuess("unknown", 0.0, tuple(scores[:3]))
    conf = top[1] / (top[1] + second[1] + 1e-9)
    conf = round(min(0.99, 0.35 + conf * 0.65 if top[1] >= 8 else conf * 0.8), 2)
    return TypeGuess(top[0], conf, tuple(scores[:3]))
