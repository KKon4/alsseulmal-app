// 문서 읽기 테스트 공용 자료 (ADR-015): 가상 임대차계약서의 점검 결과·기한 홈
import type { DeadlineHome, DeadlineOut, DocOut, DocSample, DocTermOut, DocTermsOut, GlossaryOut } from '../src/api/client'

export const LEASE_TEXT = `주택임대차표준계약서 (가상 예시)
[특약사항]
② 시설물의 수리 및 수선은 사유를 불문하고 모두 임차인이 부담한다.
③ 임차인은 2026. 11. 28.까지 전입신고를 마친다.
보증금 입금 계좌: 가상은행 000-00-000000 (예금주: 박타인)`

export const SAMPLES: DocSample[] = [
  { code: 'lease', title: '임대차계약서', doc_type: 'lease', segment: 'A', hint: '특약 6개 · 전입신고 기한', text: LEASE_TEXT },
  { code: 'vat', title: '부가세 납부서', doc_type: 'tax_notice', segment: 'B', hint: '납부기한 · 가산세', text: '납 부 고 지 서 (가상 예시)\n납부기한: 2026. 12. 5.' },
]

const base = { place: '', note: '', hl: [] as unknown[][], anchor: null, verified: false, done: false, snooze_until: null, remind: true, sample: true }

/** 원문에 날짜가 그대로 → 근거·확신도 높음 */
export const MOVE_IN: DeadlineOut = {
  ...base,
  id: 11,
  document_id: 5,
  doc_title: '임대차계약서 (가상 예시)',
  code: 'lease.move_in',
  title: '전입신고',
  due_date: '2026-11-28',
  dday: 3,
  dlabel: 'D-3',
  place: '주민센터 또는 정부24',
  note: '확정일자와 같은 날 받으세요.',
  basis: '특약 ③ (원문)',
  provenance: 'sourced',
  expert: false,
  confidence: 0.9,
  conf_label: '높음',
  quote: '③ 임차인은 2026. 11. 28.까지 전입신고를 마친다.',
  hl: [[7, 20, 'date']],
}
/** 원문에 날짜가 없음 → 확인 필요 (기준일로 다시 계산할 수 있다) */
export const FIXED_DATE: DeadlineOut = {
  ...base,
  id: 12,
  document_id: 5,
  doc_title: '임대차계약서 (가상 예시)',
  code: 'lease.fixed_date',
  title: '확정일자 받기',
  due_date: '2026-11-28',
  dday: 3,
  dlabel: 'D-3',
  place: '주민센터 또는 인터넷등기소',
  note: '전입신고와 같은 날 · 계약서 원본 지참.',
  basis: '주택임대차보호법 제3조의2(확정일자와 우선변제) — 일반 규칙 · 검수 전',
  provenance: 'derived',
  expert: false,
  confidence: 0.6,
  conf_label: '보통',
  quote: null,
  anchor: { key: 'move_in', label: '입주(전입)일', date: '2026-11-24' },
}
/** 확신 낮음 → 전문가 확인 필요 */
export const GUARANTEE: DeadlineOut = {
  ...base,
  id: 13,
  document_id: 5,
  doc_title: '임대차계약서 (가상 예시)',
  code: 'lease.guarantee',
  title: '전세보증보험 가입 검토',
  due_date: '2026-12-08',
  dday: 13,
  dlabel: 'D-13',
  place: 'HUG·HF·SGI 중 택1',
  note: '법으로 정한 기한이 아니라 권장 시점이에요.',
  basis: '법정 기한 아님 — 권장 시점',
  provenance: 'derived',
  expert: true,
  confidence: 0.35,
  conf_label: '낮음',
  quote: null,
}
export const REPORT: DeadlineOut = { ...FIXED_DATE, id: 14, code: 'lease.report', title: '주택 임대차 계약 신고', due_date: '2026-12-21', dday: 26, dlabel: 'D-26', anchor: { key: 'contract', label: '계약일', date: '2026-11-21' } }
export const DONE_ITEM: DeadlineOut = { ...MOVE_IN, id: 15, code: 'lease.balance', title: '잔금 지급', done: true, quote: null, hl: [] }

export const DOC: DocOut = {
  id: null,
  saved: false,
  doc_type: 'lease',
  doc_type_label: '임대차계약서',
  type_confidence: 0.98,
  type_candidates: [{ code: 'lease', label: '임대차계약서', score: 38 }],
  title: '임대차계약서 (가상 예시)',
  source: 'sample',
  lang: 'ko',
  level: 'easy',
  segment: 'A',
  sample: true,
  summary: '임대차계약서로 보여요. 확인할 곳 2곳(위험 높음 2곳), 기한 3건을 찾았어요.',
  facts: [{ key: 'deposit', label: '보증금', value: '1억 2,000만원' }],
  findings: [
    {
      id: null,
      code: 'lease.repair_all_tenant',
      severity: 'high',
      title: '모든 수리비를 임차인이 내도록 적혀 있어요',
      explain: '고장 나거나 낡아서 생기는 수리는 보통 집주인이 해야 하는데, 이 문장은 이유와 상관없이 전부 세입자가 내라고 해요.',
      ai_note: '',
      action: '서명 전에 물어보세요: 보일러·누수·배관처럼 큰 수리도 제가 내나요?',
      basis: '특약 ② (원문) · 민법 제623조(임대인의 수선 의무)',
      confidence: 0.8,
      conf_label: '높음',
      origin: 'rule',
      expert: false,
      quote: '② 시설물의 수리 및 수선은 사유를 불문하고 모두 임차인이 부담한다.',
      start: 26,
      end: 64,
      hl: [
        [10, 11, 'conj'],
        [25, 27, 'qty'],
      ],
      more: 0,
    },
    {
      id: null,
      code: 'lease.account_holder',
      severity: 'high',
      title: '보증금 받는 계좌의 예금주가 임대인과 달라 보여요',
      explain: '계약서의 임대인은 김가상인데, 돈을 보내는 계좌의 예금주는 박타인으로 적혀 있어요.',
      ai_note: '',
      action: '보내기 전에 물어보세요: 예금주가 임대인 본인인가요?',
      basis: '원문',
      confidence: 0.6,
      conf_label: '보통',
      origin: 'rule',
      expert: false,
      quote: '보증금 입금 계좌: 가상은행 000-00-000000 (예금주: 박타인)',
      start: 99,
      end: 139,
      hl: [],
      more: 0,
    },
  ],
  deadlines: [
    { ...MOVE_IN, id: null, document_id: null, doc_title: null },
    { ...FIXED_DATE, id: null, document_id: null, doc_title: null },
    { ...GUARANTEE, id: null, document_id: null, doc_title: null },
  ],
  checklist: ['보증금을 보내는 계좌의 예금주가 임대인 본인인지'],
  warnings: [],
  counts: { high: 2, mid: 0, low: 0, info: 0, deadlines: 3, ai: 0 },
  text: LEASE_TEXT,
  text_saved: false,
  llm: { available: false, used: false, note: '' },
  disclaimer: '알쓸말은 서류를 쉽게 풀어 주는 정보 서비스예요. 법률·세무·노무 자문이나 대행이 아니며, 규칙과 근거는 전문가 검수 전이에요.',
  created_at: null,
}

/** 회원이 점검해 저장된 문서 (id 5) */
export const SAVED_DOC: DocOut = {
  ...DOC,
  id: 5,
  saved: true,
  findings: DOC.findings.map((f, i) => ({ ...f, id: 100 + i })),
  deadlines: [MOVE_IN, FIXED_DATE, GUARANTEE],
  created_at: '2026-11-25T03:00:00Z',
}

export const HOME_A: DeadlineHome = {
  segment: 'A',
  scope: 'week',
  window_days: 7,
  count: 2,
  title: '기한 카드',
  subtitle: '임대차계약서 (가상 예시) · 다음 기한 3건',
  band: { n: 2, title: '이번 주 처리할 기한 2건', sub: '놓치면 되돌리기 어려워요 · 알림 09:00' },
  next: [MOVE_IN, FIXED_DATE, GUARANTEE],
  later: [REPORT],
  done: [DONE_ITEM],
  season: [],
  season_label: null,
  season_tip: null,
  alerts_on: true,
  alert_time: '09:00',
  season_on: true,
  preview: { deadline_id: 11, title: '전입신고 D-3 · 11/28까지', body: '주민센터 또는 정부24 · 특약 ③ 기준' },
}

export const VAT: DeadlineOut = {
  ...MOVE_IN,
  id: 21,
  document_id: 6,
  doc_title: '부가세 납부서 (가상 예시)',
  code: 'tax.pay',
  title: '부가가치세 납부 (고지서)',
  due_date: '2026-12-05',
  dday: 10,
  dlabel: 'D-10',
  place: '홈택스·손택스 · 은행 · 가상계좌',
  basis: '고지서의 납부기한 (원문)',
  quote: '납부기한: 2026. 12. 5.',
  hl: [[6, 18, 'date']],
}
export const HOME_B: DeadlineHome = {
  ...HOME_A,
  segment: 'B',
  scope: 'month',
  window_days: 30,
  count: 1,
  title: '기한 달력',
  subtitle: '일·사업 · 11월 신고 시즌 · 다음 기한 1건',
  band: { n: 1, title: '이번 달 처리할 기한 1건', sub: '가산세·과태료 예방 · 시즌 알림 켜짐' },
  next: [VAT],
  later: [],
  done: [],
  season: [
    { code: 'income_tax_mid-2026-11', title: '종합소득세 중간예납', due_date: '2026-11-30', dday: 5, dlabel: 'D-5', place: '홈택스', note: '고지서가 와요.', basis: '소득세법 제65조', added: false },
    { code: 'withholding-2026-12', title: '원천세 신고·납부 · 4대보험료 납부', due_date: '2026-12-10', dday: 15, dlabel: 'D-15', place: '홈택스 · 4대보험정보연계센터', note: '급여를 준 다음 달 10일까지.', basis: '소득세법 제128조', added: true },
  ],
  season_label: '11월 신고 시즌',
  preview: { deadline_id: 21, title: '부가가치세 납부 (고지서) D-10 · 12/5까지', body: '홈택스·손택스 · 은행 · 가상계좌 · 고지서의 납부기한 기준' },
}

// ---------- 서류 용어 (ADR-016) ----------
const g = (code: string, term: string, domain: string, domain_label: string, easy: string, extra: Partial<GlossaryOut['terms'][number]> = {}) => ({
  code,
  term,
  name: term,
  domain,
  domain_label,
  easy,
  detail: '',
  check: '',
  basis: '',
  aliases: [] as string[],
  ...extra,
})
export const GLOSSARY: GlossaryOut = {
  domains: [
    { code: 'lease', label: '임대차', count: 2 },
    { code: 'registry', label: '등기부', count: 1 },
    { code: 'tax', label: '세금', count: 1 },
  ],
  terms: [
    g('lease.move_in_report', '전입신고', 'lease', '임대차', '이사한 집으로 주소를 옮겼다고 주민센터에 알리는 일이에요. 이사한 날부터 14일 안에 해야 해요.', {
      detail: '집을 넘겨받고 전입신고를 마치면 그다음 날부터 대항력이 생겨요.',
      check: '이사하는 날 전입신고를 할 수 있나요?',
      basis: '주민등록법 제16조 · 주택임대차보호법 제3조',
      aliases: ['주소 이전'],
    }),
    g('lease.account_holder', '예금주', 'lease', '임대차', '그 계좌의 주인이에요.', { check: '예금주가 임대인 본인인가요?' }),
    g('registry.mortgage', '근저당권', 'registry', '등기부', '집주인이 이 집을 담보로 돈을 빌렸다는 표시예요.', { basis: '민법 제357조(근저당)', aliases: ['저당권', '근저당'] }),
    g('tax.penalty_tax', '가산세', 'tax', '세금', '세금을 늦게 신고하거나 늦게·적게 냈을 때 벌로 더 붙는 세금이에요.'),
  ],
}
const MOVE_QUOTE = '③ 임차인은 2026. 11. 28.까지 전입신고를 마친다.'
const HOLDER_QUOTE = '보증금 입금 계좌: 가상은행 000-00-000000 (예금주: 박타인)'
const span = (word: string): [number, number] => [LEASE_TEXT.indexOf(word), LEASE_TEXT.indexOf(word) + word.length]
/** 가상 임대차계약서(LEASE_TEXT)에 나온 사전 용어 — 처음 나온 문장과 원문 자리까지 */
export const DOC_TERMS: DocTermOut[] = [
  {
    code: 'lease.move_in_report',
    term: '전입신고',
    name: '전입신고',
    domain: 'lease',
    domain_label: '임대차',
    explain: GLOSSARY.terms[0].easy,
    check: GLOSSARY.terms[0].check,
    basis: GLOSSARY.terms[0].basis,
    count: 1,
    clause: '특약 ③',
    quote: MOVE_QUOTE,
    hl: [[MOVE_QUOTE.indexOf('전입신고'), MOVE_QUOTE.indexOf('전입신고') + 4, 'term']],
    spans: [span('전입신고')],
  },
  {
    code: 'lease.account_holder',
    term: '예금주',
    name: '예금주',
    domain: 'lease',
    domain_label: '임대차',
    explain: GLOSSARY.terms[1].easy,
    check: GLOSSARY.terms[1].check,
    basis: '',
    count: 1,
    clause: '',
    quote: HOLDER_QUOTE,
    hl: [[HOLDER_QUOTE.indexOf('예금주'), HOLDER_QUOTE.indexOf('예금주') + 3, 'term']],
    spans: [span('예금주')],
  },
]
/** GET /api/docs/terms — 서버에는 코드·횟수·조항만 있다 (문장은 없다) */
export const MY_TERMS: DocTermsOut[] = [
  {
    document_id: 5,
    title: '임대차계약서 (가상 예시)',
    doc_type: 'lease',
    doc_type_label: '임대차계약서',
    sample: true,
    created_at: '2026-11-25T03:00:00Z',
    terms: DOC_TERMS.map((t) => ({ code: t.code, count: t.count, clause: t.clause ?? '' })),
  },
]
