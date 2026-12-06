// 문서 읽기 화면 공용 (ADR-015): 언어·수준 목록, 확인할 곳·기한 카드의 표시 규칙, 계측
import { api, type DeadlineOut, type DocLang, type DocLevel, type FindingOut, type Segment } from '../api/client'
import { i18nOn } from './i18n'

export const LANGS: { code: DocLang; label: string }[] = [
  { code: 'ko', label: '한국어' },
  { code: 'en', label: 'English' },
  { code: 'zh', label: '中文' },
  { code: 'vi', label: 'Tiếng Việt' },
  { code: 'ja', label: '日本語' },
]
export const LEVELS: { code: DocLevel; label: string }[] = [
  { code: 'easy', label: '쉬운 말' },
  { code: 'detail', label: '자세히' },
]
export const SEGMENTS: { code: Exclude<Segment, ''>; label: string; head: string; sub: string }[] = [
  // 이름에 안에서 쓰는 기호(A·B)를 붙이지 않는다 — 화면에는 사람이 읽는 말만.
  // 사람(임차인·사업주)이 아니라 읽는 서류의 묶음으로 부른다 — 근로계약서는 일하는 사람도 받는다 (유저테스트 2026-11-28, R12)
  { code: 'A', label: '집 계약', head: '집 계약 서류', sub: '전세·월세 계약서, 등기부등본, 특약' },
  { code: 'B', label: '일·사업', head: '일·사업 서류', sub: '근로계약서, 세금 고지서, 세무서 공문, 지원사업 공고' },
]
/** 음성 인식(Web Speech)에 넘기는 언어 코드 */
export const SPEECH_LANG: Record<DocLang, string> = { ko: 'ko-KR', en: 'en-US', zh: 'zh-CN', vi: 'vi-VN', ja: 'ja-JP' }

export const DOC_TYPES: { code: string; label: string }[] = [
  { code: 'lease', label: '임대차계약서' },
  { code: 'registry', label: '등기부등본' },
  { code: 'tax_notice', label: '세금 고지서' },
  { code: 'official_letter', label: '공문' },
  { code: 'labor_contract', label: '근로계약서' },
  { code: 'grant_notice', label: '지원사업 공고' },
  { code: 'bill', label: '요금·과태료' },
]

export const SEVERITY: Record<FindingOut['severity'], { label: string; cls: string }> = {
  high: { label: '위험 높음', cls: 'danger' },
  mid: { label: '주의', cls: 'accent' },
  low: { label: '참고', cls: '' },
  info: { label: '알아 두기', cls: 'teal' },
}

/**
 * 누구 입장에서 본 것인가 (유저테스트 R12: 사업주를 골라도 근로계약서는 일하는 사람 입장으로 보였다).
 * 규칙이 그 사람을 지키는 조항을 기준으로 쓰여 있다 — 점검 결과에 한 줄로 밝힌다.
 */
export const VIEWPOINT: Record<string, string> = {
  lease: '세입자 입장에서 봤어요',
  registry: '세입자 입장에서 봤어요',
  labor_contract: '일하는 사람 입장에서 봤어요',
  tax_notice: '받은 사람 입장에서 봤어요',
  official_letter: '받은 사람 입장에서 봤어요',
  grant_notice: '신청하는 사람 입장에서 봤어요',
  bill: '받은 사람 입장에서 봤어요',
}

/** 설명을 문장마다 나눈다 — 첫 문장(무슨 뜻인지)을 굵게 보여 주려고 (유저테스트 R12: '자세히'가 한 문단이라 읽기 어렵다) */
export function sentences(text: string): string[] {
  return (text || '')
    .replace(/((?:요|다|죠|음)[.!?])\s+/g, '$1\n')
    .replace(/([a-z0-9)%][.!?])\s+(?=[A-Z])/g, '$1\n')
    .split('\n')
    .map((x) => x.trim())
    .filter(Boolean)
}

export type Tag = { label: string; cls: '' | 'src' | 'warn' | 'bell' | 'ok' }

/** 근거 태그에 쓰는 짧은 이름: '특약 ③ (원문) · 민법 …' → '특약 ③' */
export function sourceName(basis: string): string {
  return basis.split(' · ')[0].replace(' (원문)', '').trim()
}

/**
 * 기한 카드의 태그 (보고서 그림 6): 날짜가 어디서 왔는지를 한눈에.
 *  원문 날짜 → [근거 특약 ③][확신도 높음] · 계산한 날짜 → [계산한 날짜 · 확인 필요] · 원문에 없음 → [확인 필요]
 *  확신 낮음·전문 영역 → [전문가 확인 필요][확신도 낮음] · 사용자가 대조함 → [내가 확인함]
 */
export function deadlineTags(d: DeadlineOut, alert: { on: boolean; time: string } | null): Tag[] {
  const tags: Tag[] = []
  const src = sourceName(d.basis)
  const fict = d.sample ? ' (가상)' : ''
  if (d.provenance === 'sourced') {
    tags.push({ label: `근거 ${src || '원문'}${fict}`, cls: 'src' })
    if (!d.expert) tags.push({ label: `확신도 ${d.conf_label}`, cls: '' })
  } else if (d.provenance === 'computed') {
    tags.push({ label: `근거 ${src || '원문'}${fict}`, cls: 'src' })
    tags.push(d.verified ? { label: '내가 확인함', cls: 'ok' } : { label: '계산한 날짜 · 확인 필요', cls: 'warn' })
  } else if (d.provenance === 'user') {
    tags.push({ label: '내가 고친 날짜', cls: 'ok' })
  } else if (!d.expert) {
    tags.push(d.verified ? { label: '내가 확인함', cls: 'ok' } : { label: d.provenance === 'season' ? '일반 일정 · 확인 필요' : '확인 필요', cls: 'warn' })
  }
  if (d.expert) {
    tags.push({ label: '전문가 확인 필요', cls: 'warn' })
    tags.push({ label: `확신도 ${d.provenance === 'sourced' ? '낮음' : d.conf_label}`, cls: '' })
  }
  if (d.provenance === 'sourced' && d.verified) tags.push({ label: '내가 확인함', cls: 'ok' })
  if (!d.done && alert) {
    const until = d.snooze_until ? new Date(d.snooze_until) : null
    if (until && until.getTime() > Date.now()) tags.push({ label: `스누즈 ~${hhmm(until)}`, cls: 'bell' })
    else if (alert.on && d.remind) tags.push({ label: `알림 ${alert.time}`, cls: 'bell' })
  }
  return tags
}

export const hhmm = (d: Date) => `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`

const WD = '일월화수목금토'
const WD_EN = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
/** '11/28(토)까지' · 지난 기한은 '11/20(금) 지남'. 화면의 틀이 영어면 'by 11/28(Sat)' · '11/20(Fri) — passed' */
export function dueText(d: Pick<DeadlineOut, 'due_date' | 'dday'>): string {
  const [y, m, day] = d.due_date.split('-').map(Number)
  const date = new Date(y, m - 1, day)
  if (i18nOn()) {
    const en = `${m}/${day}(${WD_EN[date.getDay()]})`
    return d.dday < 0 ? `${en} — passed` : `by ${en}`
  }
  const base = `${m}/${day}(${WD[date.getDay()]})`
  return d.dday < 0 ? `${base} 지남` : `${base}까지`
}

/** D-day 칩 색: 지남·3일 안 = 급함, 14일 안 = 곧, 그 밖 = 여유 */
export function ddayClass(d: DeadlineOut): string {
  if (d.done) return 'ok'
  if (d.dday <= 3) return ''
  return d.dday <= 14 ? 'soon' : 'ok'
}

/** MVP2 계측 — 실패해도 화면은 그대로 (조용히 버린다) */
export function track(name: string, props: Record<string, string | number | boolean | null> = {}) {
  void api.event(name, props).catch(() => undefined)
}

/** 전문가 확인이 필요할 때 안내하는 공공 상담 창구 (번호는 바뀔 수 있다 — 화면에 안내) */
export const HELPLINES: { name: string; tel: string; when: string; seg: Segment | 'AB' }[] = [
  { name: '대한법률구조공단', tel: '132', when: '임대차 계약·보증금 분쟁 무료 법률 상담', seg: 'A' },
  { name: '주택도시보증공사(HUG)', tel: '1566-9009', when: '전세보증금 반환보증 가입 조건', seg: 'A' },
  { name: '국세상담센터', tel: '126', when: '세금 고지서·소명 요청·신고 기한', seg: 'B' },
  { name: '고용노동부 고객상담센터', tel: '1350', when: '근로계약·임금·4대보험', seg: 'B' },
  { name: '외국인종합안내센터', tel: '1345', when: '다국어 상담 (체류·생활 행정)', seg: 'AB' },
  { name: '정부민원안내', tel: '110', when: '어디에 물어야 할지 모를 때', seg: 'AB' },
]

/** 요금 안내 — BMC 수익원 [추정]. 결제는 아직 없다 (MVP2에서 지불의사를 확인하는 값) */
export const PLANS: { code: string; seg: 'A' | 'B'; name: string; price: string; desc: string }[] = [
  { code: 'A_once', seg: 'A', name: '계약 안전 점검 패스', price: '9,900원 / 건', desc: '계약서·등기부 한 건의 확인할 곳과 기한 카드' },
  { code: 'A_life', seg: 'A', name: '계약 생애주기 패스', price: '19,900원', desc: '서명 전 점검부터 전입·갱신·반환 알림까지 한 계약 전체' },
  { code: 'B_month', seg: 'B', name: '사업주 구독', price: '월 19,900원', desc: '고지서·공문·근로계약서 점검과 신고·납부 기한 달력, 시즌 알림' },
]
