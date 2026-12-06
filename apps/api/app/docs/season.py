"""시즌 달력 — 사업주 B (BMC 고객 관계 '시즌 알림', HMW 9 '월·분기·연 반복 문서를 한 곳의 기한 달력으로').

문서와 상관없이 해마다·달마다 돌아오는 신고·납부 일정. 모두 '일반 일정'이라 확인 필요로 표시한다.
기한이 토·일이면 다음 월요일로 옮긴다(공휴일은 반영하지 못한다).
"""

from dataclasses import dataclass
from datetime import date

from app.docs import text as T


@dataclass(frozen=True)
class SeasonRule:
    code: str
    title: str
    month: int  # 0 = 매월
    day: int
    place: str
    note: str
    basis: str
    season: str  # 시즌 이름 ('' 이면 매월 일정)


RULES: tuple[SeasonRule, ...] = (
    SeasonRule(
        "vat_final",
        "부가가치세 확정신고·납부",
        1,
        25,
        "홈택스",
        "7~12월(2기) 실적. 일반과세자·간이과세자 모두.",
        "부가가치세법 제49조",
        "부가세 신고 시즌",
    ),
    SeasonRule(
        "pay_statement",
        "근로소득 지급명세서 제출 (연말정산)",
        3,
        10,
        "홈택스",
        "지난해 직원 급여의 연말정산 결과를 제출해요.",
        "소득세법 제164조",
        "연말정산 시즌",
    ),
    SeasonRule(
        "vat_prelim_1",
        "부가가치세 예정고지 납부",
        4,
        25,
        "홈택스",
        "개인 일반과세자는 고지서가 와요. 금액이 작으면 고지가 없을 수 있어요.",
        "부가가치세법 제48조",
        "부가세 신고 시즌",
    ),
    SeasonRule(
        "income_tax",
        "종합소득세 확정신고·납부",
        5,
        31,
        "홈택스",
        "지난해 사업소득. 성실신고확인 대상은 6월 말까지.",
        "소득세법 제70조",
        "종합소득세 신고 시즌",
    ),
    SeasonRule(
        "vat_final_1",
        "부가가치세 확정신고·납부",
        7,
        25,
        "홈택스",
        "1~6월(1기) 실적. 일반과세자.",
        "부가가치세법 제49조",
        "부가세 신고 시즌",
    ),
    SeasonRule(
        "vat_prelim_2",
        "부가가치세 예정고지 납부",
        10,
        25,
        "홈택스",
        "개인 일반과세자는 고지서가 와요. 금액이 작으면 고지가 없을 수 있어요.",
        "부가가치세법 제48조",
        "부가세 신고 시즌",
    ),
    SeasonRule(
        "income_tax_mid",
        "종합소득세 중간예납",
        11,
        30,
        "홈택스",
        "고지서가 와요. 받았다면 서류 넣기로 납부기한을 확인하세요.",
        "소득세법 제65조",
        "신고 시즌",
    ),
    SeasonRule(
        "withholding",
        "원천세 신고·납부 · 4대보험료 납부",
        0,
        10,
        "홈택스 · 4대보험정보연계센터",
        "직원에게 급여를 준 다음 달 10일까지. 반기 납부 승인 사업자는 1월·7월.",
        "소득세법 제128조",
        "",
    ),
)
BY_CODE = {r.code: r for r in RULES}


@dataclass(frozen=True)
class SeasonItem:
    code: str  # 규칙 코드 + 연월 (예: income_tax_mid-2026-11)
    title: str
    due: date
    place: str
    note: str
    basis: str
    season: str


def upcoming(today: date, horizon_days: int = 75) -> list[SeasonItem]:
    """오늘부터 horizon_days 안에 돌아오는 시즌 일정 (가까운 순)."""
    out: list[SeasonItem] = []
    for r in RULES:
        months = [(today.year + (today.month - 1 + i) // 12, (today.month - 1 + i) % 12 + 1) for i in range(0, 14)]
        for y, m in months:
            if r.month and r.month != m:
                continue
            due = T.next_weekday(date(y, m, r.day))
            delta = (due - today).days
            if 0 <= delta <= horizon_days:
                out.append(SeasonItem(f"{r.code}-{y}-{m:02d}", r.title, due, r.place, r.note, r.basis, r.season))
                if r.month:
                    break
    return sorted(out, key=lambda s: s.due)


def label(today: date, items: list[SeasonItem], within: int = 30) -> str | None:
    """시즌 모드 이름 — 30일 안에 연·분기 일정이 있으면 '11월 신고 시즌'."""
    for it in items:
        if it.season and (it.due - today).days <= within:
            return f"{it.due.month}월 {it.season}"
    return None


# 임차인 A: 이사철(BMC 채널 '이사철 2~3월, 8~9월') 안내 — 기한이 아니라 안내 문구
def moving_season(today: date) -> str | None:
    if today.month in (2, 3, 8, 9):
        return "이사철이에요 — 계약 전에 등기부와 특약을 넣어 점검해 보세요."
    return None
