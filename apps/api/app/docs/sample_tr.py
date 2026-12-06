"""예시 서류 7종의 발췌 번역(영어) — 유저테스트 R4 '원문과 번역을 함께' (ADR-019).

발췌는 늘 문서의 한 조각(text.segments)이다. 예시 서류의 조각 93개마다 영어 번역을 미리 둔다.
 - 날짜 자리표시자({+3} · {+3k} · {-12c})는 samples.py 와 같다. 번역 쪽은 ISO(YYYY-MM-DD)로 채운다.
 - 찾을 때는 오늘 날짜로 다시 그리지 않는다. 한국어 조각을 정규식으로 바꿔 **발췌에서 날짜를 읽는다** —
   어제 넣은 예시 서류를 오늘 다시 열어도, 기한 탭에서 봐도, 기기의 날짜가 서버와 달라도 같은 번역이 나온다.
 - 서버는 영어 요청이 이 조각이면 LLM 없이 이 번역을 준다. 프로토타입(build_v3.py)도 같은 표를 쓴다.
 - 모든 번역은 quote_tr.check 를 통과해야 한다 (tests/test_doc_translate.py 가 여러 날짜로 확인한다).
   예시 서류의 글을 고치면 이 표의 한국어 조각도 고쳐야 한다 — 안 고치면 테스트가 깨진다.
번역은 Claude가 쓴 것이다(사람 검수 전) — 화면에는 'AI 번역 · 참고용'으로 나간다.
"""

import re
from datetime import date, timedelta

from app.docs.samples import _PH

# (예시 서류 코드) → ((한국어 조각, 영어), ...) — 한국어 조각은 엔진이 나눈 그대로(정규화한 글), 날짜만 자리표시자
SAMPLE_TR: dict[str, tuple[tuple[str, str], ...]] = {
    "lease": (
        ("주택임대차표준계약서 (가상 예시)", "Standard Residential Lease Agreement (fictional sample)"),
        (
            "임대인 김가상과 임차인 이예시는 아래와 같이 임대차 계약을 체결한다.",
            "The landlord Kim Ga-sang and the tenant Lee Ye-si enter into the lease agreement as follows.",
        ),
        ("[임차주택의 표시]", "[Description of the Leased House]"),
        (
            "소재지: 서울특별시 가상구 예시로 12, 302호 (다세대주택)",
            "Address: Unit 302, 12 Yesi-ro, Gasang-gu, Seoul (multi-household house)",
        ),
        ("임대할 부분: 302호 전부 (전용면적 29.7㎡)", "Leased part: all of Unit 302 (exclusive area 29.7 m²)"),
        ("[계약내용]", "[Terms of the Contract]"),
        (
            "제1조(보증금과 차임) 보증금 금 120,000,000원, 차임 월 금 300,000원(매월 25일 지급)으로 한다.",
            "Article 1 (Deposit and Rent) The deposit is KRW 120,000,000 and the rent is KRW 300,000 per month "
            "(paid on the 25th of every month).",
        ),
        (
            "계약금 금 12,000,000원은 계약 시 지급하고, 잔금 금 108,000,000원은 {-1}에 지급한다.",
            "A down payment of KRW 12,000,000 is paid when the contract is signed, "
            "and the balance of KRW 108,000,000 is paid on {-1}.",
        ),
        (
            "제2조(임대차기간) 임대인은 임차주택을 {-1}까지 임차인에게 인도하고, 임대차기간은 인도일로부터 {+729}까지로 한다.",
            "Article 2 (Lease Term) The landlord hands over the house to the tenant by {-1}, "
            "and the lease term runs from the handover date until {+729}.",
        ),
        (
            "제3조(입주 전 수리) 임대인과 임차인은 입주 전 수리가 필요한 시설에 대하여 협의한다.",
            "Article 3 (Repairs Before Move-in) The landlord and the tenant discuss "
            "the facilities that need repair before move-in.",
        ),
        (
            "제4조(임차주택의 사용·관리·수선) 임차인은 임대인의 동의 없이 임차주택의 구조를 변경하거나 전대할 수 없다.",
            "Article 4 (Use, Management and Repair of the House) The tenant may not change the structure of the house "
            "or sublet it without the landlord's consent.",
        ),
        (
            "제5조(계약의 해지) 임차인이 2기의 차임액에 달하도록 차임을 연체한 때에는 임대인은 계약을 해지할 수 있다.",
            "Article 5 (Termination) If the tenant's overdue rent reaches the amount of 2 rent periods, "
            "the landlord may terminate the contract.",
        ),
        (
            "제6조(계약의 종료) 임대차계약이 종료된 경우 임차인은 임차주택을 원래의 상태로 복구하여 임대인에게 반환하고, "
            "임대인은 보증금을 임차인에게 반환한다.",
            "Article 6 (End of the Contract) When the lease ends, the tenant restores the house to its original "
            "condition and returns it to the landlord, and the landlord returns the deposit to the tenant.",
        ),
        ("[특약사항]", "[Special Terms]"),
        (
            "① 임대인은 잔금 지급일 다음 날까지 임차주택에 근저당권 등 새로운 권리를 설정하지 않는다.",
            "① Until the day after the balance payment date, the landlord shall not create any new rights, "
            "such as a collateral mortgage (geunjeodang), on the house.",
        ),
        (
            "② 시설물의 수리 및 수선은 사유를 불문하고 모두 임차인이 부담한다.",
            "② The tenant bears all repairs and maintenance of the facilities, regardless of the reason.",
        ),
        (
            "③ 임차인은 {+3}까지 전입신고를 마친다.",
            "③ The tenant completes the move-in report (jeonip singo) by {+3}.",
        ),
        (
            "④ 임차인이 계약기간 중 중도 해지하는 경우, 새로운 임차인이 입주할 때까지의 차임과 중개보수는 임차인이 부담한다.",
            "④ If the tenant ends the contract early during the term, the tenant pays the rent until a new tenant "
            "moves in, as well as the brokerage fee.",
        ),
        (
            "⑤ 보증금은 새로운 임차인이 구해진 후에 반환하기로 한다.",
            "⑤ The deposit is to be returned after a new tenant has been found.",
        ),
        ("⑥ 관리비는 별도로 하며 임차인이 부담한다.", "⑥ Maintenance fees are separate and are paid by the tenant."),
        ("{-4}", "{-4}"),
        (
            "임대인: 김가상 (서명) 주소: 서울특별시 가상구 예시로 12",
            "Landlord: Kim Ga-sang (signature) Address: 12 Yesi-ro, Gasang-gu, Seoul",
        ),
        ("임차인: 이예시 (서명) 연락처: 010-0000-0000", "Tenant: Lee Ye-si (signature) Phone: 010-0000-0000"),
        (
            "보증금 입금 계좌: 가상은행 000-00-000000 (예금주: 박타인)",
            "Account for the deposit: Gasang Bank 000-00-000000 (account holder: Park Ta-in)",
        ),
    ),
    "registry": (
        (
            "등기사항전부증명서(말소사항 포함) - 집합건물 (가상 예시)",
            "Certificate of All Registered Matters (including cancelled entries) - Condominium Building "
            "(fictional sample)",
        ),
        (
            "[집합건물] 서울특별시 가상구 예시로 12 제3층 제302호",
            "[Condominium Building] 12 Yesi-ro, Gasang-gu, Seoul, Floor 3, Unit 302",
        ),
        (
            "【 표 제 부 】 (전유부분의 건물의 표시)",
            "【 Title Section 】 (description of the exclusively owned part of the building)",
        ),
        (
            "1 2015년3월10일 제3층 제302호 철근콘크리트구조 29.7㎡",
            "1 2015-03-10 Floor 3, Unit 302, reinforced concrete structure, 29.7 m²",
        ),
        ("【 갑 구 】 (소유권에 관한 사항)", "【 Section A (Gap-gu) 】 (matters of ownership)"),
        (
            "순위번호 1 소유권보존 2015년3월10일 제1234호 소유자 최처음 700101-*******",
            "Rank 1 Preservation of ownership 2015-03-10 No. 1234 Owner Choi Cheo-eum 700101-*******",
        ),
        (
            "순위번호 2 소유권이전 2021년6월15일 제5678호 2021년5월20일 매매 소유자 김가상 800202-******* "
            "거래가액 금150,000,000원",
            "Rank 2 Transfer of ownership 2021-06-15 No. 5678 2021-05-20 sale Owner Kim Ga-sang 800202-******* "
            "Transaction price KRW 150,000,000",
        ),
        (
            "순위번호 3 가압류 2026년9월2일 제9012호 2026년9월1일 서울가상지방법원의 가압류 결정(2026카단0000) "
            "청구금액 금20,000,000원 채권자 주식회사 가상캐피탈",
            "Rank 3 Provisional seizure 2026-09-02 No. 9012 2026-09-01 provisional seizure order of the Seoul Gasang "
            "District Court (2026kadan0000) Claim amount KRW 20,000,000 Creditor Gasang Capital Co., Ltd.",
        ),
        (
            "【 을 구 】 (소유권 이외의 권리에 관한 사항)",
            "【 Section B (Eul-gu) 】 (matters of rights other than ownership)",
        ),
        (
            "순위번호 1 근저당권설정 2021년6월15일 제5679호 2021년6월15일 설정계약 채권최고액 금96,000,000원 "
            "채무자 김가상 근저당권자 주식회사 가상은행",
            "Rank 1 Collateral mortgage (geunjeodang) set 2021-06-15 No. 5679 2021-06-15 Setting contract "
            "Maximum secured amount KRW 96,000,000 Debtor Kim Ga-sang Mortgagee Gasang Bank Co., Ltd.",
        ),
        (
            "순위번호 2 근저당권설정 2024년2월1일 제2345호 2024년2월1일 설정계약 채권최고액 금36,000,000원 "
            "채무자 김가상 근저당권자 가상새마을금고",
            "Rank 2 Collateral mortgage (geunjeodang) set 2024-02-01 No. 2345 2024-02-01 Setting contract "
            "Maximum secured amount KRW 36,000,000 Debtor Kim Ga-sang Mortgagee Gasang Saemaeul Geumgo (credit union)",
        ),
        ("-- 이 하 여 백 --", "-- Nothing follows --"),
        ("열람일시 : {-12c} 14시02분05초", "Viewed at: {-12c} 14:02:05"),
    ),
    "special": (
        (
            "부동산 임대차계약서 [특약사항] (월세 계약 · 가상 예시)",
            "Real Estate Lease Agreement [Special Terms] (monthly rent contract · fictional sample)",
        ),
        (
            "임대인 한가상과 임차인 오예시는 보증금 금 5,000,000원, 차임 월 금 450,000원의 임대차 계약에 다음 특약을 둔다.",
            "The landlord Han Ga-sang and the tenant Oh Ye-si add the following special terms to the lease "
            "with a deposit of KRW 5,000,000 and a monthly rent of KRW 450,000.",
        ),
        ("[특약사항]", "[Special Terms]"),
        (
            "1. 본 계약은 임차인이 {+6}에 입주하는 것을 조건으로 한다.",
            "1. This contract is conditional on the tenant moving in on {+6}.",
        ),
        (
            "2. 임차인은 계약갱신요구권을 행사하지 않기로 한다.",
            "2. The tenant agrees not to exercise the right to request renewal of the contract.",
        ),
        ("3. 차임은 1년 후 10% 인상할 수 있다.", "3. The rent may be raised by 10% after 1 year."),
        (
            "4. 임차인이 차임을 1회라도 연체하면 임대인은 즉시 계약을 해지할 수 있다.",
            "4. If the tenant is late with the rent even 1 time, the landlord may terminate the contract immediately.",
        ),
        (
            "5. 퇴실 시 도배, 장판 및 입주 청소 비용은 임차인이 부담한다.",
            "5. When moving out, the tenant pays for wallpapering, floor covering and move-in cleaning.",
        ),
        (
            "6. 임대인은 건물의 누수, 도난, 화재에 대하여 책임을 지지 않는다.",
            "6. The landlord is not responsible for leaks, theft or fire in the building.",
        ),
        (
            "7. 반려동물 사육 및 실내 흡연을 금지하며, 위반 시 보증금에서 원상복구 비용을 공제한다.",
            "7. Keeping pets and smoking indoors are prohibited, and if this is violated, the cost of restoring "
            "the original condition is deducted from the deposit.",
        ),
        ("{-1}", "{-1}"),
    ),
    "vat": (
        (
            "납 부 고 지 서 겸 영 수 증 (납세자용) (가상 예시)",
            "Tax Payment Notice and Receipt (taxpayer's copy) (fictional sample)",
        ),
        (
            "세목: 부가가치세 귀속: 2026년 2기 예정",
            "Tax item: value-added tax (VAT) Period: 2026, period 2 (preliminary)",
        ),
        (
            "납세자: 가상상회 (대표 박사장) 사업자등록번호: 000-00-00000",
            "Taxpayer: Gasang Store (representative Park Sa-jang) Business registration number: 000-00-00000",
        ),
        ("납부기한: {+10}", "Payment due date: {+10}"),
        (
            "납부할 세액: 금 1,250,000원 (부가가치세 1,250,000원)",
            "Tax to pay: KRW 1,250,000 (VAT KRW 1,250,000)",
        ),
        ("전자납부번호: 0126-1234-56-78901234", "Electronic payment number: 0126-1234-56-78901234"),
        (
            "납부기한까지 내지 않으면 납부지연가산세가 붙습니다.",
            "If you do not pay by the due date, a late-payment penalty tax is added.",
        ),
        (
            "납부기한이 지난 뒤에는 납부기한 다음 날부터 하루 단위로 가산세가 계산됩니다.",
            "After the due date has passed, the penalty tax is calculated per day from the day after the due date.",
        ),
        (
            "이 고지에 이의가 있으면 고지서를 받은 날부터 90일 이내에 이의신청, 심사청구 또는 심판청구를 할 수 있습니다.",
            "If you disagree with this notice, you may file an objection, a request for review or a request for "
            "adjudication within 90 days from the day you received the notice.",
        ),
        (
            "납부 방법: 홈택스(손택스), 은행 창구, 가상계좌",
            "How to pay: Hometax (Sontax app), a bank counter, or a virtual account",
        ),
        (
            "가상세무서장 (인) 문의: 국세상담센터 126",
            "Head of Gasang Tax Office (seal) Inquiries: National Tax Consultation Center 126",
        ),
    ),
    "letter": (
        ("가 상 세 무 서", "Gasang Tax Office"),
        ("수신: 가상상회 대표 박사장 귀하", "To: Park Sa-jang, Representative of Gasang Store"),
        ("제목: 과세자료 해명 안내 (가상 예시)", "Subject: Request to explain taxation data (fictional sample)"),
        (
            "문서번호: 소득세과-2026-0000 시행일: {-3}",
            "Document number: Income Tax Division-2026-0000 Date of issue: {-3}",
        ),
        (
            "1. 귀하의 사업과 관련하여 2025년 귀속 종합소득세 신고 내용과 우리 세무서가 보유한 과세자료에 차이가 있어 "
            "해명을 요청드립니다.",
            "1. Regarding your business, there is a difference between your global income tax return for the 2025 "
            "tax year and the taxation data held by our tax office, so we ask you to explain it.",
        ),
        (
            "2. 해명 대상: 2025년 신용카드 매출 자료와 신고 수입금액의 차이 금 8,400,000원",
            "2. Subject of explanation: the difference of KRW 8,400,000 between your 2025 credit card sales data "
            "and the income you reported",
        ),
        ("3. 제출기한: {+7}까지", "3. Submission deadline: by {+7}"),
        (
            "4. 제출서류: 매출 관련 장부, 세금계산서 및 통장 거래내역 사본",
            "4. Documents to submit: sales ledgers, tax invoices, and copies of bank account transaction records",
        ),
        ("5. 제출 방법: 홈택스, 우편 또는 방문", "5. How to submit: Hometax, mail, or a visit"),
        (
            "6. 위 기한까지 해명자료를 제출하지 아니하거나 해명 내용이 타당하지 아니한 경우에는 과세자료의 내용대로 "
            "세금이 부과될 수 있습니다.",
            "6. If you do not submit the explanation by the deadline above, or if your explanation is not valid, "
            "tax may be imposed according to the taxation data.",
        ),
        (
            "담당자: 소득세과 김조사 (02-000-0000)",
            "Contact: Kim Jo-sa, Income Tax Division (02-000-0000)",
        ),
        ("가상세무서장 (직인 생략)", "Head of Gasang Tax Office (official seal omitted)"),
    ),
    "labor": (
        ("표준근로계약서 (가상 예시)", "Standard Employment Contract (fictional sample)"),
        (
            '가상상회(이하 "사업주")와 정직원(이하 "근로자")은 다음과 같이 근로계약을 체결한다.',
            'Gasang Store (the "Employer") and Jeong Jik-won (the "Worker") enter into the employment contract '
            "as follows.",
        ),
        (
            "1. 근로개시일: {+2}부터 (수습기간 3개월, 수습 중에는 급여의 80% 지급)",
            "1. Start date: from {+2} (probation period 3 months; 80% of the wage is paid during probation)",
        ),
        ("2. 근무장소: 가상상회 매장", "2. Workplace: the Gasang Store shop"),
        ("3. 업무의 내용: 매장 판매 및 재고 관리", "3. Duties: in-store sales and inventory management"),
        (
            "4. 소정근로시간: 09시 00분부터 19시 00분까지 (주 6일 근무)",
            "4. Contractual working hours: from 09:00 to 19:00 (6 days a week)",
        ),
        (
            "5. 임금: 월급 2,000,000원 (연장·야간·휴일근로수당 등 제 수당을 포함한다)",
            "5. Wage: monthly salary KRW 2,000,000 (including all allowances such as overtime, night and holiday "
            "work allowances)",
        ),
        (
            "- 임금지급일: 매월 10일, 근로자 명의 예금통장에 입금",
            "- Payday: the 10th of every month, paid into a bank account in the worker's name",
        ),
        (
            "6. 근로자가 1년 이내에 퇴사하는 경우 교육비 명목으로 금 1,000,000원을 배상한다.",
            "6. If the worker quits within 1 year, the worker pays KRW 1,000,000 in compensation as training costs.",
        ),
        (
            "7. 기타: 이 계약에 정함이 없는 사항은 근로기준법령에 의한다.",
            "7. Other: matters not set out in this contract follow the Labor Standards Act and its regulations.",
        ),
        ("{-1}", "{-1}"),
        ("사업주: 가상상회 대표 박사장 (서명)", "Employer: Park Sa-jang, Representative of Gasang Store (signature)"),
        ("근로자: 정직원 (서명)", "Worker: Jeong Jik-won (signature)"),
    ),
    "grant": (
        (
            "2026년 가상시 소상공인 경영환경 개선 지원사업 공고 (가상 예시)",
            "2026 Gasang City Small Business Environment Improvement Support Program Notice (fictional sample)",
        ),
        (
            "1. 사업목적: 관내 소상공인의 노후 점포 환경 개선을 지원합니다.",
            "1. Purpose: we support small businesses in the city in improving the environment of old shops.",
        ),
        (
            "2. 지원대상: 공고일 현재 가상시에 사업자등록을 두고 6개월 이상 영업 중인 소상공인으로서, "
            "상시근로자 수가 5인 미만이고 직전 연도 매출액이 3억원 이하인 업체",
            "2. Eligibility: small businesses registered in Gasang City as of the notice date and operating for "
            "6 months or more, with fewer than 5 regular employees and sales of KRW 300,000,000 or less "
            "in the previous year",
        ),
        (
            "3. 지원내용: 점포 환경 개선 비용의 80%, 업체당 최대 300만원 (부가가치세 제외)",
            "3. Support: 80% of the shop improvement cost, up to KRW 3,000,000 per business (excluding VAT)",
        ),
        (
            "4. 신청기간: {+3} ~ {+20} 18:00까지 (예산 소진 시 조기 마감)",
            "4. Application period: {+3} ~ {+20} 18:00 (closes early when the budget runs out)",
        ),
        (
            "5. 제외대상: 국세 또는 지방세 체납 중인 업체, 최근 3년 이내 동일 사업 지원을 받은 업체, 유흥·사행성 업종, "
            "휴업 또는 폐업 중인 업체",
            "5. Excluded: businesses in arrears on national or local taxes, businesses that received support from "
            "the same program within the last 3 years, entertainment or gambling businesses, and businesses that "
            "are suspended or closed",
        ),
        (
            "6. 제출서류: 신청서, 사업자등록증 사본, 매출 증빙자료 및 견적서",
            "6. Documents to submit: application form, copy of the business registration certificate, proof of "
            "sales, and a quotation",
        ),
        (
            "7. 유의사항: 지원금을 받은 후 2년 이내에 폐업하거나 사업장을 관외로 이전하는 경우 지원금을 환수할 수 있습니다.",
            "7. Note: if you close the business or move it outside the city within 2 years after receiving the "
            "grant, the grant may be taken back.",
        ),
        (
            "8. 문의: 가상시 소상공인지원센터 (000-000-0000)",
            "8. Inquiries: Gasang City Small Business Support Center (000-000-0000)",
        ),
    ),
}

# 자리표시자의 꼴(samples.render 와 같다) → 날짜를 읽는 정규식
DATE_RX = {
    "": r"(\d{4})\. (\d{1,2})\. (\d{1,2})\.",
    "k": r"(\d{4})년 (\d{1,2})월 (\d{1,2})일",
    "c": r"(\d{4})년(\d{1,2})월(\d{1,2})일",
}


def _compile(ko: str) -> tuple[re.Pattern[str], list[str]]:
    """'③ 임차인은 {+3}까지 …' → 날짜 자리를 잡는 정규식과 자리표시자 순서."""
    parts: list[str] = []
    toks: list[str] = []
    at = 0
    for m in _PH.finditer(ko):
        parts.append(re.escape(ko[at : m.start()]))
        parts.append(DATE_RX[m.group(2)])
        toks.append(m.group(0))
        at = m.end()
    parts.append(re.escape(ko[at:]))
    return re.compile("".join(parts)), toks


_EXACT: dict[str, str] = {}
_PATTERNS: list[tuple[re.Pattern[str], list[str], str]] = []
for _rows in SAMPLE_TR.values():
    for _ko, _en in _rows:
        if _PH.search(_ko):
            _rx, _toks = _compile(_ko)
            _PATTERNS.append((_rx, _toks, _en))
        else:
            _EXACT[_ko] = _en


def lookup(quote: str) -> str | None:
    """발췌가 예시 서류의 조각이면 그 영어 번역(날짜는 발췌에 적힌 날짜를 ISO로). 아니면 None."""
    q = quote.strip()
    if q in _EXACT:
        return _EXACT[q]
    for rx, toks, en in _PATTERNS:
        m = rx.fullmatch(q)
        if m is None:
            continue
        days: dict[str, date] = {}
        nums = [int(x) for x in m.groups()]
        try:
            for i, tok in enumerate(toks):
                day = date(nums[3 * i], nums[3 * i + 1], nums[3 * i + 2])
                if days.setdefault(tok, day) != day:  # 같은 자리표시자는 같은 날짜여야 한다
                    raise ValueError(tok)
        except ValueError:
            continue
        return _fill(en, days)
    return None


def _fill(en: str, days: dict[str, date]) -> str:
    return _PH.sub(lambda mm: days[mm.group(0)].isoformat(), en)


def render_en(en_template: str, today: date) -> str:
    """영어 번역의 자리표시자를 오늘 기준 날짜(ISO)로 — 테스트용."""
    return _PH.sub(lambda m: (today + timedelta(days=int(m.group(1)))).isoformat(), en_template)
