// 용어 탭 = 서류 용어 (ADR-016): 넣은 서류에 나온 어려운 말을 쉬운 말로. 피벗 전의 조직 말 학습(옵션 모듈 O1)은 기본으로 보이지 않는다.
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { rememberQuotes } from '../src/lib/docCache'
import { features } from '../src/lib/features'
import { decodeBytes } from '../src/lib/readText'
import { findInText, searchTerms } from '../src/lib/terms'
import { useStore } from '../src/store'
import { DOC, DOC_TERMS, GLOSSARY, LEASE_TEXT, MY_TERMS, SAMPLES, SAVED_DOC } from './docFixtures'
import { callsTo, loginAs, mockApi, ok, renderApp, resetAll } from './helpers'

const routes = { 'GET /api/docs/glossary': () => ok(GLOSSARY), 'GET /api/docs/samples': () => ok(SAMPLES) }
const TRIAL_DOC = { ...DOC, terms: DOC_TERMS }

beforeEach(() => {
  resetAll({ screen: 'docs', tokens: null, onboarded: false })
  features.o1 = false // 제품의 기본 상태
})
afterEach(() => {
  features.o1 = true
})

describe('용어 탭 = 서류 용어 (옵션 모듈 O1 은 닫혀 있다)', () => {
  it('용어 탭을 눌러도 조직·세대 고르기로 가지 않는다 — 서류가 없으면 서류 넣기를 권한다', async () => {
    mockApi(routes)
    renderApp()
    expect([...document.querySelectorAll('#tabbar .tab')].map((e) => e.getAttribute('data-tab'))).toEqual(['docs', 'deadlines', 'terms', 'settings'])
    fireEvent.click(document.querySelector('#tabbar [data-tab="terms"]')!)
    expect(useStore.getState().screen).toBe('terms')
    expect(await screen.findByRole('heading', { name: '용어' })).toBeInTheDocument()
    expect(await screen.findByText('아직 넣은 서류가 없어요')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '어느 조직에 새로 합류하셨나요?' })).toBeNull()
    expect(screen.queryByRole('button', { name: /조직 말 학습/ })).toBeNull()
    expect(document.body.textContent).not.toMatch(/우리 조직|이전 조직|세대|개발팀|학습/)
    // 옛 화면으로 가는 길(딥링크·알림 액션)도 용어 탭으로 온다
    useStore.getState().go('docs')
    useStore.getState().openTerms('learn')
    expect(useStore.getState().screen).toBe('terms')
    expect(callsTo('POST', '/api/events').filter((c) => (c.body as { name: string }).name === 'o1_open')).toHaveLength(0)
  })

  it('설정에도 조직 말 학습 항목이 없다', async () => {
    mockApi(routes)
    useStore.setState({ screen: 'settings' })
    renderApp()
    expect(await screen.findByRole('heading', { name: '설정' })).toBeInTheDocument()
    expect(screen.queryByText(/조직 말 학습/)).toBeNull()
    expect(screen.queryByText('우리 조직')).toBeNull()
    expect(screen.queryByText('수위 높은 표현 가리기')).toBeNull()
  })

  it('방금 점검한 서류에 나온 말이 서류별로 모인다 → 시트(쉬운 뜻 · 확인할 것 · 내 서류의 문장) → 원문에서 보기 (비회원 체험)', async () => {
    mockApi(routes)
    useStore.setState({ doc: TRIAL_DOC, docText: LEASE_TEXT, screen: 'terms' })
    renderApp()
    expect(await screen.findByText('내 서류 1건 · 찾은 말 2개')).toBeInTheDocument()
    const doc = document.querySelector('.term-doc')!
    expect(within(doc as HTMLElement).getByText('임대차계약서 (가상 예시)')).toBeInTheDocument()
    expect(doc.textContent).toContain('체험(저장 안 됨)')
    expect([...doc.querySelectorAll('.termrow .t')].map((e) => e.textContent)).toEqual(['전입신고', '예금주'])
    expect(callsTo('GET', '/api/docs/terms')).toHaveLength(0) // 비회원은 서버에 저장된 것이 없다
    fireEvent.click(doc.querySelector('[data-term="lease.move_in_report"]')!)
    const sheet = document.getElementById('termSheet')!
    expect(sheet.textContent).toContain('이사한 날부터 14일 안에 해야 해요')
    expect(sheet.textContent).toContain('확인할 것')
    expect(sheet.textContent).toContain('내 서류 1건에 나와요')
    expect(sheet.querySelector('.quote-box')!.textContent).toContain('[가상 예시 원문]')
    expect(sheet.querySelector('mark.hl-term')!.textContent).toBe('전입신고')
    expect(sheet.textContent).toContain('근거 주민등록법 제16조')
    expect(sheet.textContent).toContain('전문가 검수 전')
    fireEvent.click(within(sheet).getByRole('button', { name: /원문에서 보기/ }))
    await waitFor(() => expect(useStore.getState().screen).toBe('doc'))
    const marks = await waitFor(() => {
      const m = document.querySelectorAll('#fullText mark.hl-term')
      expect(m).toHaveLength(1)
      return m
    })
    expect(marks[0].textContent).toBe('전입신고')
    expect(document.querySelectorAll('#fullText .ft-mark')).toHaveLength(0) // 용어를 볼 때는 확인할 곳 표시를 잠시 내린다
    expect(document.getElementById('termFocusNote')!.textContent).toContain('나온 곳 1곳')
    fireEvent.click(screen.getByRole('button', { name: '모든 표시로 돌아가기' }))
    expect(document.querySelectorAll('#fullText mark.hl-term')).toHaveLength(0)
    expect(document.querySelectorAll('#fullText .ft-mark').length).toBeGreaterThan(0)
  })

  it('회원: 저장된 서류의 용어를 서버에서 받고, 문장은 이 기기의 보관함에서 채운다 (원문 미저장)', async () => {
    mockApi({ ...routes, 'GET /api/docs/terms': () => ok(MY_TERMS), 'GET /api/deadlines': () => ok({ count: 0, next: [], later: [], done: [], season: [] }) })
    rememberQuotes({ ...SAVED_DOC, terms: DOC_TERMS }) // 이 기기에서 넣은 서류
    loginAs({ screen: 'terms' })
    renderApp()
    expect(await screen.findByText('내 서류 1건 · 찾은 말 2개')).toBeInTheDocument()
    fireEvent.click(document.querySelector('.term-doc [data-term="lease.account_holder"]')!)
    expect(document.querySelector('#termSheet .quote-box')!.textContent).toContain('예금주: 박타인')
    expect(document.querySelector('#termSheet mark.hl-term')!.textContent).toBe('예금주')
    fireEvent.click(within(document.getElementById('termSheet')!).getByRole('button', { name: '닫기' }))
    // 다른 기기(보관함 없음): 뜻풀이는 그대로, 문장은 없다고 알린다
    localStorage.clear()
    fireEvent.click(document.querySelector('.term-doc [data-term="lease.move_in_report"]')!)
    expect(document.getElementById('termSheet')!.textContent).toContain('이 말이 적힌 문장은 서류를 넣은 기기에만 있어요')
    expect(document.getElementById('termSheet')!.textContent).toContain('특약 ③')
  })

  it('찾기: 사전에 있으면 뜻을, 지금 보는 서류에 있으면 그 문장을 — 사전에 없는 말의 뜻은 지어내지 않는다', async () => {
    mockApi(routes)
    useStore.setState({ doc: TRIAL_DOC, docText: LEASE_TEXT, screen: 'terms' })
    renderApp()
    const input = await screen.findByLabelText('용어 찾기')
    fireEvent.change(input, { target: { value: '근저당' } })
    expect([...document.querySelectorAll('#termFound .termrow .t')].map((e) => e.textContent)).toEqual(['근저당권'])
    expect(document.getElementById('termNoPlace')).not.toBeNull()
    fireEvent.change(input, { target: { value: '전입신고' } })
    expect(document.querySelector('#termFound .tcount')!.textContent).toBe('×1') // 내 서류에 나온 횟수
    expect(document.querySelector('#termPlaces mark.hl-term')!.textContent).toBe('전입신고')
    fireEvent.change(input, { target: { value: '박타인' } }) // 사전에 없는 말이지만 서류에는 있다
    expect(document.getElementById('termUnknown')!.textContent).toContain('뜻을 지어내지 않아요')
    expect(document.querySelector('#termPlaces .quote-box')!.textContent).toContain('예금주: 박타인')
    fireEvent.change(input, { target: { value: '스파이크' } })
    expect(document.getElementById('termUnknown')).not.toBeNull()
    expect(document.getElementById('termPlaces')).toBeNull()
    expect(callsTo('GET', '/api/lookup')).toHaveLength(0) // 조직 말 찾기(AI 조사)는 부르지 않는다
  })

  it('전체 사전: 분야로 거르고, 내 서류에 나온 말을 표시한다', async () => {
    mockApi(routes)
    useStore.setState({ doc: TRIAL_DOC, docText: LEASE_TEXT, screen: 'terms' })
    renderApp()
    fireEvent.click(await screen.findByRole('tab', { name: /전체 사전/ }))
    expect(document.querySelectorAll('#termAll .termrow')).toHaveLength(4)
    expect([...document.querySelectorAll('#termAll .termrow .tag.teal')].map((e) => e.closest('.termrow')!.getAttribute('data-term'))).toEqual(['lease.account_holder', 'lease.move_in_report'])
    fireEvent.click(screen.getByRole('radio', { name: '세금' }))
    expect([...document.querySelectorAll('#termAll .termrow .t')].map((e) => e.textContent)).toEqual(['가산세'])
    fireEvent.click(document.querySelector('#termAll .termrow')!)
    expect(document.getElementById('termSheet')!.textContent).toContain('넣은 서류에는 이 말이 나오지 않았어요')
  })

  it('점검 결과: 글 안의 밑줄 친 말을 누르면 그 자리에서 뜻 (발췌 · 원문 전체) → 원문에서 보기 → 용어 탭', async () => {
    mockApi(routes)
    useStore.setState({ doc: TRIAL_DOC, docText: LEASE_TEXT, screen: 'doc' })
    renderApp()
    expect(screen.getByRole('button', { name: '용어 2' })).toBeInTheDocument() // 한눈에의 칩
    expect(document.getElementById('docTermChips')).toBeNull() // 칩 묶음 대신 한 줄
    expect(screen.getByRole('button', { name: '용어 2개 ›' })).toBeInTheDocument()
    // 확인할 곳을 펴면 발췌 안의 사전 용어에 밑줄 — 누르면 그 자리에서 뜻
    fireEvent.click(screen.getByRole('button', { name: /예금주가 임대인과 달라 보여요/ }))
    const tm = document.querySelector('.finding.open .quote-box .tm') as HTMLElement
    expect(tm.textContent).toBe('예금주')
    fireEvent.click(tm)
    expect(document.getElementById('termSheet')!.textContent).toContain('그 계좌의 주인이에요')
    expect(callsTo('POST', '/api/events').map((c) => c.body)).toContainEqual({ name: 'term_open', props: { code: 'lease.account_holder', from: 'inline', mine: true } })
    fireEvent.click(within(document.getElementById('termSheet')!).getByRole('button', { name: '닫기' }))
    expect(document.querySelector('.finding.open')).not.toBeNull() // 뜻을 봐도 펼친 항목은 그대로
    // 원문 전체: 확인할 곳은 색칠, 용어는 밑줄 — 색칠한 문장 안의 용어를 누르면 문장이 아니라 용어가 열린다
    fireEvent.click(screen.getByRole('button', { name: /원문 전체/ }))
    expect([...document.querySelectorAll('#fullText .tm')].map((e) => e.textContent)).toEqual(['전입신고', '예금주'])
    fireEvent.click(document.querySelector('#fullText .tm[data-term="lease.move_in_report"]')!)
    expect(document.querySelector('#termSheet .quote-box')!.textContent).toContain('전입신고를 마친다')
    fireEvent.click(within(document.getElementById('termSheet')!).getByRole('button', { name: /원문에서 보기/ }))
    await waitFor(() => expect(document.querySelectorAll('#fullText mark.hl-term')).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: '용어 2개 ›' }))
    expect(useStore.getState().screen).toBe('terms')
  })
})

describe('글 파일은 이 기기에서 읽는다 (서버로 올리지 않는다)', () => {
  const cp949 = new Uint8Array([0xc0, 0xfc, 0xc0, 0xd4, 0xbd, 0xc5, 0xb0, 0xed]) // '전입신고' (CP949)
  it('글자 부호를 알아서 판별한다: UTF-8 · BOM · CP949', () => {
    expect(decodeBytes(new TextEncoder().encode('전입신고'))).toBe('전입신고')
    expect(decodeBytes(new Uint8Array([0xef, 0xbb, 0xbf, ...new TextEncoder().encode('납부기한')]))).toBe('납부기한')
    expect(decodeBytes(cp949)).toBe('전입신고')
  })
  it('.txt 파일을 고르면 이 기기에서 읽어 바로 점검한다 (/docs/extract 는 부르지 않는다) · 옛 한글(HWP)은 다른 형식으로 저장하라고 알린다', async () => {
    mockApi({ ...routes, 'POST /api/docs/analyze': () => ok({ ...DOC, title: '세금 고지서 · 11/28', sample: false, source: 'pdf' }) })
    useStore.setState({ screen: 'doc-new' })
    renderApp()
    const input = screen.getByLabelText('서류 파일') as HTMLInputElement
    fireEvent.change(input, { target: { files: [new File([cp949, new TextEncoder().encode(' 2026. 11. 28.')], '특약.txt', { type: 'text/plain' })] } })
    await waitFor(() => expect(useStore.getState().screen).toBe('doc'))
    expect(callsTo('POST', '/api/docs/analyze')[0].body).toMatchObject({ text: '전입신고 2026. 11. 28.', source: 'pdf', sample: null })
    expect(document.getElementById('readNote')).toHaveTextContent('글 파일에서 읽었어요. 날짜·금액은 원본과 맞춰 보세요.')
    expect(callsTo('POST', '/api/docs/extract')).toHaveLength(0)
    useStore.getState().go('doc-new')
    fireEvent.change(await screen.findByLabelText('서류 파일'), { target: { files: [new File([new Uint8Array([0xd0, 0xcf, 0x11, 0xe0])], '계약서.hwp')] } })
    expect(await screen.findByText(/옛 한글\(HWP\)·옛 워드\(\.doc\) 파일은 여기서 바로 읽지 못해요/)).toBeInTheDocument()
    expect(callsTo('POST', '/api/docs/extract')).toHaveLength(0)
    expect(callsTo('POST', '/api/docs/analyze')).toHaveLength(1)
  })
})

describe('용어 찾기 (lib/terms.ts — 서버 glossary.search 와 같은 순서)', () => {
  it('표제어 → 다른 이름 → 뜻풀이, 띄어쓰기는 무시, 없으면 빈 목록', () => {
    const t = GLOSSARY.terms
    expect(searchTerms(t, '근저당').map((x) => x.term)).toEqual(['근저당권'])
    expect(searchTerms(t, ' 전입 신고 ')[0].term).toBe('전입신고')
    expect(searchTerms(t, '주소이전')[0].term).toBe('전입신고') // 다른 이름
    expect(searchTerms(t, '주민센터').map((x) => x.term)).toEqual(['전입신고']) // 뜻풀이 안의 낱말
    expect(searchTerms(t, '담보').map((x) => x.term)).toEqual(['근저당권']) // 뜻풀이 안의 낱말
    expect(searchTerms(t, '세').map((x) => x.term)).toEqual(['가산세'])
    expect(searchTerms(t, '스파이크')).toEqual([])
    expect(searchTerms(t, '  ')).toEqual([])
  })
  it('서류 원문에서 글자 그대로 찾는다', () => {
    const r = findInText('임차인', LEASE_TEXT)
    expect(r.total).toBe(2)
    expect(r.places[0].text.slice(r.places[0].hl[0][0], r.places[0].hl[0][1])).toBe('임차인')
    expect(findInText('가', LEASE_TEXT).total).toBe(0) // 한 글자는 찾지 않는다
  })
})
