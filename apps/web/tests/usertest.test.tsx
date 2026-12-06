// 유저테스트(2026-11-28) 개선의 부품 시험: 화면의 말 옮기기(lib/i18n) · 워드·한글 읽기(lib/readOffice) · 캘린더 파일(lib/ics) ·
// 서명 전 체크 표시(lib/docChecks) · 영어로 시작하는 사람 · '서명 전에 볼 것' · '내 서류는 어떻게 되나요?' · '어떻게 찾았나요?'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { DocGuide } from '../src/api/client'
import { loadChecks, saveChecks } from '../src/lib/docChecks'
import { applyI18n, i18nMisses, i18nOn, i18nSeen, setI18nLang, tx } from '../src/lib/i18n'
import EN from '../src/lib/i18n/en.json'
import { icsText } from '../src/lib/ics'
import { officeXmlToText, readOfficeBytes } from '../src/lib/readOffice'
import { features } from '../src/lib/features'
import { deviceDocLang, useStore } from '../src/store'
import { DOC, FIXED_DATE, LEASE_TEXT, MOVE_IN, SAMPLES } from './docFixtures'
import { callsTo, mockApi, ok, renderApp, resetAll } from './helpers'
import { docx, hwpx, zip } from './officeFixtures'

const GUIDE: DocGuide = {
  types: [
    { code: 'lease', label: '임대차계약서', label_en: 'Lease contract', segment: 'A', checklist: ['임대인이 등기부의 소유자와 같은 사람인지(대리인이면 위임장·인감증명서)', '보증금을 보내는 계좌의 예금주가 임대인 본인인지'] },
    { code: 'labor_contract', label: '근로계약서', label_en: 'Employment contract', segment: 'B', checklist: ['서명한 계약서를 한 부씩 나눠 가졌는지', '입사일 기준 4대보험 취득신고 기한'] },
  ],
  rules: 53,
}

beforeEach(() => resetAll({ screen: 'docs', tokens: null }))

describe('화면의 말 옮기기 (lib/i18n — 프로토타입과 같은 사전)', () => {
  it('사전 그대로 · 숫자 틀 · 이름 틀(사전에 있으면 옮긴다) · 그대로 두는 틀 · 가운뎃점 조각 · 한국어면 그대로', () => {
    expect(tx('서류 넣기')).toBe('서류 넣기') // 한국어 화면
    setI18nLang('en')
    expect(i18nOn()).toBe(true)
    expect(tx('서류 넣기')).toBe('Add a document')
    expect(tx('기한 6건 모두 보기')).toBe('See all 6 deadlines')
    expect(tx('임대차계약서 (가상 예시)')).toBe('Lease contract (sample)')
    expect(tx('‘위험 높음’만 보는 중')).toBe('Showing only ‘High risk’')
    expect(tx('내 서류에서 ‘박타인’이(가) 나온 곳')).toBe('Where ‘박타인’ appears in your documents') // {raw}: 사용자가 친 말은 그대로
    expect(tx('임대차계약서 · 위험 높음 2곳 · 확인할 곳 6곳')).toBe('Lease contract · 2 high risk · 6 to check')
    expect(tx('근거 특약 ② (원문) · 민법 제623조(임대인의 수선 의무)')).toBe("Basis: Special term ② (original) · Civil Act Art. 623 (landlord's duty to repair)")
    expect(tx('기한 n건 모두 보기')).toBe('기한 n건 모두 보기') // {n} 은 숫자만 받는다
    expect(tx('사전에 없는 한국어')).toBe('사전에 없는 한국어')
    setI18nLang('ko')
    expect(tx('서류 넣기')).toBe('서류 넣기')
  })

  it('그려진 글자·속성을 옮기고, 서류의 원문(발췌·원문 전체)과 data-nt 는 건드리지 않는다 · 한국어로 돌아가면 되돌린다 · 빠진 말을 모은다', () => {
    document.body.innerHTML = `<div id="t"><h2>서류 넣기</h2><input placeholder="서류 내용을 여기에 붙여넣으세요"><b data-nt>한국어</b>
      <div class="quote-box"><span class="q-label">원문</span> 임대인은 수리한다</div><div class="quote-box missing">넣은 서류에는 이 글자 그대로는 나오지 않아요.</div>
      <div class="fulltext">보증금 금 1억원</div><p>사전에 없는 화면 문장이에요</p></div>`
    setI18nLang('en')
    const t = document.getElementById('t')!
    expect(t.querySelector('h2')!.textContent).toBe('Add a document')
    expect(t.querySelector('input')!.getAttribute('placeholder')).toBe('Paste the document text here')
    expect(t.querySelector('[data-nt]')!.textContent).toBe('한국어')
    expect(t.querySelector('.q-label')!.textContent).toBe('Original')
    expect(t.querySelector('.quote-box')!.textContent).toContain('임대인은 수리한다')
    expect(t.querySelector('.quote-box.missing')!.textContent).toBe('These exact letters do not appear in your documents.')
    expect(t.querySelector('.fulltext')!.textContent).toBe('보증금 금 1억원')
    expect(i18nMisses()).toEqual(['사전에 없는 화면 문장이에요'])
    expect(i18nSeen()['서류 넣기']).toBe('Add a document')
    expect(document.documentElement.lang).toBe('en')
    setI18nLang('ko')
    expect(t.querySelector('h2')!.textContent).toBe('서류 넣기')
    expect(t.querySelector('input')!.getAttribute('placeholder')).toBe('서류 내용을 여기에 붙여넣으세요')
    expect(document.documentElement.lang).toBe('ko')
    applyI18n(t) // 한국어에서는 아무것도 바꾸지 않는다
    expect(t.querySelector('h2')!.textContent).toBe('서류 넣기')
    t.remove() // 다음 시험의 화면에 남지 않게
  })

  it('사전의 꼴: 비어 있는 값이 없고, 영어의 자리표시는 열쇠에 있는 것만', () => {
    for (const [k, v] of Object.entries(EN as Record<string, string>)) {
      if (k.startsWith('//')) continue
      expect(v.trim(), k).not.toBe('')
      const keyNames = new Set([...k.matchAll(/\{(\w+)\}/g)].map((m) => m[1]))
      for (const m of v.matchAll(/\{(\w+)\}/g)) expect(keyNames.has(m[1]), `${k} → ${v}`).toBe(true)
    }
  })

  it('설명 언어의 기본값은 기기의 언어를 따른다 (한국어가 아닌 기기 → English)', () => {
    const was = navigator.language
    Object.defineProperty(navigator, 'language', { value: 'en-US', configurable: true })
    expect(deviceDocLang()).toBe('en')
    Object.defineProperty(navigator, 'language', { value: 'vi-VN', configurable: true })
    expect(deviceDocLang()).toBe('vi')
    Object.defineProperty(navigator, 'language', { value: 'fr-FR', configurable: true })
    expect(deviceDocLang()).toBe('en')
    Object.defineProperty(navigator, 'language', { value: was, configurable: true })
    expect(deviceDocLang()).toBe('ko')
  })
})

/** 설명 언어 English 로 점검했을 때 서버가 돌려주는 모양 — 엔진이 영어 문안을 낸다 (유형 이름·사실 이름·근거·체크는 한국어 그대로 오고 화면이 옮긴다) */
const DOC_EN = {
  ...DOC,
  lang: 'en',
  summary: 'This looks like a lease contract. Found 2 point(s) to check (2 high) and 3 deadline(s).',
  disclaimer: 'Alsseulmal explains documents in plain words. It is not legal, tax or labor advice or representation, and its rules and bases have not been reviewed by experts yet.',
  findings: DOC.findings.map((f, i) => ({
    ...f,
    title: ['All repairs are put on the tenant', 'The account holder looks different from the landlord'][i],
    explain: ['Repairs from wear and defects are usually the landlord’s job. This sentence puts every repair on the tenant.', 'The landlord is 김가상, but the account holder is 박타인.'][i],
    action: ['Ask before signing: do I pay for big repairs like the boiler or leaks too?', 'Ask before sending: is the account holder the landlord?'][i],
  })),
  deadlines: DOC.deadlines.map((d) => ({ ...d, title: ({ 'lease.move_in': 'Move-in registration', 'lease.fixed_date': 'Get the fixed-date stamp', 'lease.guarantee': 'Consider deposit guarantee insurance' } as Record<string, string>)[d.code] })),
}

describe('영어로 쓰는 사람', () => {
  it('시작 → 문서 → 점검 결과의 틀이 영어로 (서류의 원문은 그대로), 설정에서 한국어로 돌아온다', async () => {
    features.o1 = false // 제품의 기본 상태
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/analyze': () => ok(DOC_EN), 'GET /api/docs/types': () => ok(GUIDE) })
    useStore.setState({ screen: 'start', started: false, segment: '', docLang: 'en' })
    renderApp()
    expect(await screen.findByRole('heading', { name: 'What kind of documents do you have?' })).toBeInTheDocument()
    expect(screen.getByRole('radiogroup', { name: 'Language' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    // 새로 그려진 글자는 화면이 칠해지기 전(같은 틱의 마이크로태스크)에 옮겨진다
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Please choose a document group first'))
    fireEvent.click(screen.getByRole('radio', { name: /Housing documents/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByRole('heading', { name: 'Documents' })).toBeInTheDocument()
    expect([...document.querySelectorAll('#tabbar .tab span:not(.tabcount)')].map((e) => e.textContent)).toEqual(['Documents', 'Deadlines', 'Terms', 'Settings'])
    expect(document.querySelector('#addCard h3')).toHaveTextContent('Add a document')
    expect([...document.querySelectorAll('#addCard .way span')].map((e) => e.textContent)).toEqual(['Photo', 'PDF / file', 'Paste', 'Speak'])
    fireEvent.click(await screen.findByRole('button', { name: 'Lease contract' }))
    expect(await screen.findByRole('heading', { name: 'Lease contract (sample)' })).toBeInTheDocument()
    expect(document.getElementById('docViewpoint')).toHaveTextContent("Checked from the tenant's side")
    expect(document.querySelector('#docFindings h3')).toHaveTextContent('Check before you sign or pay')
    fireEvent.click(document.querySelector('[data-code="lease.repair_all_tenant"] .f-head')!)
    const open = document.querySelector('.finding.open')!
    await waitFor(() => expect(open.querySelector('.q-label')).toHaveTextContent('[Sample original]'))
    expect(open.querySelector('.quote-box')).toHaveTextContent('사유를 불문하고 모두 임차인이 부담한다') // 원문은 그대로
    expect([...open.querySelectorAll('.dtag')].map((e) => e.textContent)).toEqual(["Basis: Special term ② (original) · Civil Act Art. 623 (landlord's duty to repair)", 'Confidence: high'])
    expect(document.querySelector('#doc .dl-row .dl-row-d')).toHaveTextContent('by 11/28(Sat)')
    expect(document.querySelector('#docSummary .facts')).toHaveTextContent('Deposit 1억 2,000만원') // 사실의 이름은 영어, 값은 서류에 적힌 그대로
    expect(screen.getByRole('checkbox', { name: "The account you send the deposit to is in the landlord's own name" }).closest('#doc')).not.toBeNull()
    expect(i18nMisses()).toEqual([]) // 이 화면들에서 사전에 없어 한국어로 남은 말이 없다
    features.o1 = true
    // 설정에서 한국어로
    useStore.getState().go('settings')
    fireEvent.click(await screen.findByRole('radio', { name: '한국어' }))
    expect(await screen.findByRole('heading', { name: '설정' })).toBeInTheDocument()
    expect(document.documentElement.lang).toBe('ko')
  })
})

describe('문서 화면: 내 서류는 어떻게 되나요? · 이용 순서 · 서명 전에 볼 것', () => {
  it('넣는 자리 바로 아래의 한 줄 → 시트 · 서류가 없으면 세 걸음 · 종류별 체크 (서류 없이)', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'GET /api/docs/types': () => ok(GUIDE) })
    renderApp()
    const line = within(document.getElementById('addCard')!).getByRole('button', { name: /로그인 전에는 서류를 저장하지 않아요/ })
    fireEvent.click(line)
    const sheet = await screen.findByRole('dialog', { name: '내 서류는 어떻게 되나요?' })
    expect(sheet).toHaveTextContent('원문은 저장하지 않아요.')
    expect(sheet).toHaveTextContent('사진·PDF는 글자만 읽고 바로 지워요.')
    expect(sheet).toHaveTextContent('주민등록번호·전화·계좌번호를 가려요')
    fireEvent.click(within(sheet).getByRole('button', { name: '닫기' }))
    expect([...document.querySelectorAll('#howSteps li:not(.step-arrow)')].map((e) => e.textContent)).toEqual(['1서류 넣기', '2확인할 곳', '3기한 알림'])
    fireEvent.click(screen.getByRole('button', { name: /서명 전에 볼 것/ }))
    const guide = await screen.findByRole('dialog', { name: '서명 전에 볼 것' })
    await within(guide).findByRole('radio', { name: '임대차계약서' })
    expect(within(guide).getByRole('radio', { name: '임대차계약서' })).toHaveAttribute('aria-checked', 'true') // 집 계약을 골랐으면
    expect([...guide.querySelectorAll('#guideList li')].map((e) => e.textContent)).toEqual(GUIDE.types[0].checklist)
    fireEvent.click(within(guide).getByRole('radio', { name: '근로계약서' }))
    expect([...guide.querySelectorAll('#guideList li')].map((e) => e.textContent)).toEqual(GUIDE.types[1].checklist)
    fireEvent.click(within(guide).getByRole('button', { name: '서류 넣기' }))
    expect(useStore.getState().screen).toBe('doc-new')
    const names = callsTo('POST', '/api/events').map((c) => (c.body as { name: string }).name)
    expect(names).toEqual(expect.arrayContaining(['privacy_open', 'guide_open', 'guide_type', 'doc_add_open']))
  })

  it('점검 결과의 “어떻게 찾았나요?”: 규칙 수 · 등급 넷의 뜻 · 근거와 확신도 · 누구 입장 · 아직 못 하는 것', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'GET /api/docs/types': () => ok(GUIDE) })
    useStore.setState({ doc: DOC, docText: LEASE_TEXT, screen: 'doc' })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '어떻게 찾았나요?' }))
    const how = await screen.findByRole('dialog', { name: '어떻게 찾았나요?' })
    await waitFor(() => expect(how).toHaveTextContent('점검 규칙 53개로'))
    expect([...how.querySelectorAll('.sevlist .tag')].map((e) => e.textContent)).toEqual(['위험 높음', '주의', '참고', '알아 두기'])
    expect(how).toHaveTextContent('세입자 입장에서 봤어요')
    expect(how).toHaveTextContent('얼마나 흔한지')
    expect(how).toHaveTextContent('전문가 검수 전')
  })

  it('등급 칩: 그 등급만 남기고 “모두 보기”로 되돌린다', async () => {
    const mixed = { ...DOC, findings: [DOC.findings[0], { ...DOC.findings[1], severity: 'mid' as const }], counts: { ...DOC.counts, high: 1, mid: 1 } }
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES) })
    useStore.setState({ doc: mixed, docText: LEASE_TEXT, screen: 'doc' })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '주의 1' }))
    expect(document.getElementById('sevFilterNote')).toHaveTextContent('‘주의’만 보는 중')
    expect([...document.querySelectorAll('#doc .finding')].map((e) => e.getAttribute('data-code'))).toEqual(['lease.account_holder'])
    fireEvent.click(screen.getByRole('button', { name: '모두 보기' }))
    expect(document.querySelectorAll('#doc .finding')).toHaveLength(2)
  })
})

describe('워드·한글 읽기 (lib/readOffice — 이 기기에서)', () => {
  it('워드: 쪼개진 조각을 빈칸 없이 잇고, 지운 글자·표시는 읽지 않는다 (압축 · 압축 안 함)', async () => {
    for (const store of [false, true]) {
      const r = await readOfficeBytes(await docx(LEASE_TEXT, { store }))
      expect(r.kind).toBe('docx')
      expect(r.text).toBe(LEASE_TEXT)
      expect(r.text).not.toContain('지운 글자')
    }
  })
  it('한글(HWPX): 구역 파일의 글자만', async () => {
    const r = await readOfficeBytes(await hwpx(LEASE_TEXT))
    expect(r).toEqual({ text: LEASE_TEXT, kind: 'hwpx' })
  })
  it('표는 한 줄에 한 행 · 문자 참조 · 줄 바꿈·탭 · 한글의 고정폭 빈칸', () => {
    expect(officeXmlToText('<w:tbl><w:tr><w:tc><w:p><w:r><w:t>보증금</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>금 1억원</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:p><w:r><w:t>가</w:t><w:br/><w:t>나</w:t><w:tab/><w:t>다&#44;라 &amp; 마</w:t></w:r></w:p>', 'w')).toBe('보증금  금 1억원  \n가\n나\t다,라 & 마\n')
    expect(officeXmlToText('<hp:p><hp:run><hp:t>계약<hp:fwSpace/>기간</hp:t></hp:run></hp:p>', 'hp')).toBe('계약 기간\n')
  })
  it('워드·한글이 아닌 압축 파일 · 압축이 아닌 파일 · 글이 없는 파일은 그렇다고 알린다', async () => {
    await expect(readOfficeBytes(await zip([['a.txt', 'x']]))).rejects.toThrow('워드(.docx)·한글(.hwpx)이 아닌 압축 파일')
    await expect(readOfficeBytes(new TextEncoder().encode('그냥 글'))).rejects.toThrow('압축 파일')
    await expect(readOfficeBytes(await zip([['word/document.xml', '<w:document><w:body><w:p/></w:body></w:document>']]))).rejects.toThrow('글이 들어 있지 않은 파일이에요')
  })
})

describe('캘린더 파일 (lib/ics)', () => {
  it('하루짜리 일정 · 하루 전 알림 · 쉼표·세미콜론 이스케이프 · 긴 줄 접기 · 원문은 넣지 않는다', () => {
    const ics = icsText([MOVE_IN, { ...FIXED_DATE, title: '확정일자 받기; 계약서 원본, 지참' }], new Date(Date.UTC(2026, 10, 25, 3, 4, 5)))
    const lines = ics.split('\r\n')
    expect(lines[0]).toBe('BEGIN:VCALENDAR')
    expect(ics).toContain('DTSTAMP:20261125T030405Z')
    expect(ics).toContain('DTSTART;VALUE=DATE:20261128\r\nDTEND;VALUE=DATE:20261129')
    expect(ics).toContain('UID:alsseulmal-11-2026-11-28@alsseulmal')
    expect(ics.replace(/\r\n /g, '')).toContain('SUMMARY:확정일자 받기\\; 계약서 원본\\, 지참 (임대차계약서 (가상 예시))')
    expect(ics.replace(/\r\n /g, '')).toContain('DESCRIPTION:주민센터 또는 정부24 · 원문에 적힌 날짜 · 알쓸말에서 내보냄')
    expect(ics.replace(/\r\n /g, '')).toContain('계산한 날짜 — 원문·기관에서 확인 필요')
    expect(lines.every((l) => l.length <= 61)).toBe(true)
    expect(ics).not.toContain(MOVE_IN.quote!)
    expect(ics.endsWith('END:VCALENDAR\r\n')).toBe(true)
  })
})

describe('서명 전 체크 표시 (lib/docChecks — 이 기기에만)', () => {
  it('저장한 서류만 남기고, 다 지우면 그 서류의 칸도 없앤다', () => {
    saveChecks(null, [0])
    expect(localStorage.getItem('alss-doc-checks')).toBeNull() // 체험(저장 안 됨)은 남기지 않는다
    saveChecks(5, [0, 2])
    expect(loadChecks(5)).toEqual([0, 2])
    saveChecks(5, [])
    expect(loadChecks(5)).toEqual([])
    expect(JSON.parse(localStorage.getItem('alss-doc-checks')!)).toEqual({})
  })
})

describe("캐릭터 '살피'의 자리 (docs/usertest-1128/03-mascot-plan.md 6장 · 11.4)", () => {
  const mascots = (root: ParentNode = document) => [...root.querySelectorAll('svg.mascot')]
  it('점검 결과: 안내 한 줄의 글머리에 살핌 하나 — 항목 줄·원문·시트에는 없다, 글자를 보태지 않는다', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'GET /api/docs/types': () => ok(GUIDE) })
    useStore.setState({ doc: DOC, docText: LEASE_TEXT, screen: 'doc' })
    renderApp()
    const why = document.getElementById('findingsWhy')!
    expect(mascots(why).map((m) => m.getAttribute('data-mood'))).toEqual(['look'])
    expect(why.textContent).toBe('잘못됐다는 뜻이 아니에요 — 한 번 더 볼 곳이에요.')
    expect(mascots()).toHaveLength(1) // 한 화면에 한 번
    expect(mascots(document.getElementById('doc')!)[0]).toHaveAttribute('aria-hidden', 'true')
    fireEvent.click(screen.getByRole('button', { name: /모든 수리비를 임차인이 내도록/ }))
    fireEvent.click(screen.getByRole('button', { name: /원문 전체/ }))
    expect(document.querySelectorAll('.finding svg.mascot, .quote-box svg.mascot, .fulltext svg.mascot, .dl-rows svg.mascot')).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: '어떻게 찾았나요?' }))
    expect(mascots(await screen.findByRole('dialog', { name: '어떻게 찾았나요?' }))).toHaveLength(0)
  })
  it('확인할 곳이 0곳이어도 살핌(웃지 않는다)', () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES) })
    useStore.setState({ doc: { ...DOC, findings: [], counts: { ...DOC.counts, high: 0 } }, docText: LEASE_TEXT, screen: 'doc' })
    renderApp()
    expect(mascots(document.getElementById('findingsNone')!).map((m) => m.getAttribute('data-mood'))).toEqual(['look'])
  })
  it('점검하는 중: 로딩 점 자리를 읽는 중 표정이 대신한다 (이름표는 그대로)', () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES) })
    useStore.setState({ screen: 'docs', docBusy: true })
    renderApp()
    const st = screen.getByRole('status', { name: '서류를 점검하는 중' })
    expect(mascots(st).map((m) => m.getAttribute('data-mood'))).toEqual(['reading'])
  })
  it('빈 상태: 용어 탭의 빈 카드 제목 줄 끝에 기본 표정', async () => {
    features.o1 = false
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'GET /api/docs/glossary': () => ok({ domains: [], terms: [] }) })
    useStore.setState({ screen: 'terms' })
    renderApp()
    await screen.findByText('아직 넣은 서류가 없어요')
    const empty = document.getElementById('termsEmpty')!
    expect(mascots(empty).map((m) => m.getAttribute('data-mood'))).toEqual(['idle'])
    expect(empty.querySelector('h3')).toHaveTextContent('아직 넣은 서류가 없어요')
    features.o1 = true
  })
})

