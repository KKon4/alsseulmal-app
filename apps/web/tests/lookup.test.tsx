// 찾기 (ADR-011): 단어 조회 → 우리 조직에서의 뜻 + 다른 데서는 → 카드 저장 (회원) / 로그인 안내 (비회원)
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useStore } from '../src/store'
import { calls, callsTo, loginAs, mockApi, ok, renderApp, resetAll } from './helpers'

const HIT = {
  query: '나중에',
  term: '나중에',
  mine: { group: 'org_new', label: '신입/이직', axis: 'org', meaning: '정말 나중에 하겠다는 뜻', nuance: '조심스러운 보류', register: '중립', polarity: 0, verified: true, examples: ['나중에 여쭤볼게요'] },
  others: [
    { group: 'gen50', label: '50대+', axis: 'gen', meaning: '거의 안 하겠다는 완곡한 거절', nuance: '', register: '거절', polarity: -1, verified: true, examples: [] },
    { group: 'org_dev', label: '개발팀', axis: 'org', meaning: '백로그로 미룬다', nuance: '', register: '', polarity: 0, verified: true, examples: ['그건 나중에 해요'] },
  ],
  team_phrases: ['나중에 다시 여쭤볼게요'],
  meaning: '정말 나중에 하겠다는 뜻',
  basis: '사전',
  confidence: 0.95,
  hint: '',
  sources: [],
  evidence_count: 0,
  examples: ['나중에 여쭤볼게요'],
  safe: true,
  hidden: 0,
  explicit: false,
}
const RESEARCHED = {
  query: '야르렁',
  term: null,
  mine: null,
  others: [{ group: '', label: '어감', axis: '', meaning: '장난스럽게 깨우는 말', nuance: '', register: '', polarity: 0, verified: false, examples: [] }],
  team_phrases: [],
  meaning: '아침 기상 밈 구호',
  basis: '지식DB',
  confidence: 0.6,
  hint: 'AI가 최신 정보로 조사한 뜻이에요(출처 1개)',
  sources: [{ title: '나무위키 야르렁', url: 'https://namu.wiki/w/야르렁' }],
  evidence_count: 0,
  examples: ['야르렁 일어나라'],
}
const UNKNOWN = { ...RESEARCHED, query: '짜마리타', others: [], meaning: '', basis: '모름', confidence: 0.25, hint: '사전·말뭉치·AI 조사 어디에도 확인되는 뜻이 없어요. 오타이거나 아주 새로운 표현일 수 있어요', sources: [], examples: [] }

beforeEach(() => {
  resetAll({ screen: 'lookup' })
  loginAs()
})

async function lookup(text: string) {
  fireEvent.change(screen.getByRole('searchbox', { name: '찾을 말' }), { target: { value: text } })
  fireEvent.click(document.querySelector('#btnLookup')!) // 하단 탭에도 '찾기'가 있다
  return screen.findByText(text, { selector: '#lookupTerm' })
}

describe('찾기', () => {
  it('안내 화면 → 조회(my는 조직 먼저, bg는 비교 집단) → 우리 조직 뜻·다른 데서는·우리 팀 말로는', async () => {
    mockApi({ 'GET /api/lookup': () => ok(HIT) })
    renderApp()
    expect(screen.getByRole('heading', { name: '모르는 말 찾기' })).toBeInTheDocument()
    expect(screen.getByText('신입/이직에서는 이런 뜻 · 다른 데서는 이렇게')).toBeInTheDocument()
    expect(screen.getByText('이렇게 써요')).toBeInTheDocument()
    await lookup('나중에')
    const url = callsTo('GET', '/api/lookup')[0].url
    expect(url).toContain('q=%EB%82%98%EC%A4%91%EC%97%90')
    expect(url).toContain('my=org_new&my=gen20') // 조직 먼저 (ADR-011)
    expect(url).toContain('bg=gen50')
    expect(url).not.toContain('bg=org') // 우리 조직은 비교 집단에서 뺀다
    expect(url).toContain('safe=true') // 수위 높은 표현 가리기 기본 켬
    expect(screen.getByText('신입/이직에서는')).toBeInTheDocument()
    expect(screen.getByText('정말 나중에 하겠다는 뜻', { selector: '#lookupMeaning' })).toBeInTheDocument()
    expect(screen.getByText(/조심스러운 보류/)).toBeInTheDocument()
    expect(screen.getByText('확신도 높음 (0.95)')).toBeInTheDocument()
    const others = document.querySelector('#lookupOthers')!
    expect(within(others as HTMLElement).getByText('거의 안 하겠다는 완곡한 거절')).toBeInTheDocument()
    expect(within(others as HTMLElement).getByText('개발팀')).toBeInTheDocument()
    expect(within(document.querySelector('#teamPhrases') as HTMLElement).getByText('나중에 다시 여쭤볼게요')).toBeInTheDocument()
    expect(screen.queryByText('이렇게 써요')).toBeNull()
    // 최근 찾은 말 칩
    expect(within(screen.getByRole('group', { name: '최근 찾은 말' })).getByRole('button', { name: '나중에' })).toBeInTheDocument()
  })

  it('학습 카드로 저장: POST /api/lookup/save (조직·다른 뜻·등가 표현) → 토스트, 다시 누르면 이미 저장', async () => {
    let n = 0
    mockApi({
      'GET /api/lookup': () => ok(HIT),
      'POST /api/lookup/save': () => ok(n++ === 0 ? { cards: 2, card_ids: [11, 12], already: false } : { cards: 0, card_ids: [], already: true }),
    })
    renderApp()
    await lookup('나중에')
    fireEvent.click(screen.getByRole('button', { name: '학습 카드로 저장' }))
    await waitFor(() => expect(callsTo('POST', '/api/lookup/save')).toHaveLength(1))
    expect(callsTo('POST', '/api/lookup/save')[0].body).toEqual({
      term: '나중에',
      meaning: '정말 나중에 하겠다는 뜻',
      my_group: 'org_new',
      other_meaning: '거의 안 하겠다는 완곡한 거절',
      team_phrases: ['나중에 다시 여쭤볼게요'],
      origin_group: 'gen50',
    })
    expect(await screen.findByText('학습 카드 2장을 저장했어요')).toBeInTheDocument()
    // 저장 뒤 버튼은 '저장됨 ✓ 바로 복습하기' → 학습 탭
    expect(screen.queryByRole('button', { name: '학습 카드로 저장' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '저장됨 ✓ 바로 복습하기' }))
    expect(useStore.getState().screen).toBe('learn')
    expect(n).toBe(1)
  })

  it('수위 높은 표현 가리기: 가린 수 안내 → 보기를 누르면 safe=false로 다시 조회, 설정은 기기에 남는다', async () => {
    mockApi({
      'GET /api/lookup': (c) =>
        ok(c.url.includes('safe=false') ? { ...HIT, safe: false, hidden: 0, examples: ['나중에 여쭤볼게요', 'ㅅㅂ 나중에 하라고'] } : { ...HIT, hidden: 1 }),
    })
    renderApp()
    expect(screen.getByRole('switch', { name: '수위 높은 표현 가리기' })).toHaveAttribute('aria-checked', 'true')
    await lookup('나중에')
    expect(screen.getByText(/수위 높은 예문·표현 1건을 가렸어요/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '보기' }))
    await waitFor(() => expect(callsTo('GET', '/api/lookup').some((c) => c.url.includes('safe=false'))).toBe(true))
    expect(await screen.findByText('ㅅㅂ 나중에 하라고')).toBeInTheDocument()
    expect(screen.queryByText(/가렸어요/)).toBeNull()
    expect(screen.getByRole('switch', { name: '수위 높은 표현 가리기' })).toHaveAttribute('aria-checked', 'false')
    expect(JSON.parse(localStorage.getItem('alss-session')!).hideExplicit).toBe(false)
  })

  it('로그인 상태면 오늘 진도·연속일 줄이 보이고 누르면 학습 탭', async () => {
    mockApi({ 'GET /api/cards/today': () => ok({ cards: [], done: 2, streak: 3, goal: 5 }) })
    renderApp()
    fireEvent.click(await screen.findByText('오늘 학습 2/5 · 연속 3일'))
    expect(useStore.getState().screen).toBe('learn')
  })

  it('비회원: 조회는 X-Trial-Token으로 되고, 저장은 로그인 화면으로 (돌아올 곳 = 찾기)', async () => {
    useStore.setState({ tokens: null })
    mockApi({ 'GET /api/lookup': () => ok(HIT) })
    renderApp()
    await lookup('나중에')
    expect(callsTo('GET', '/api/lookup')[0].headers.get('X-Trial-Token')).toBeTruthy()
    expect(callsTo('GET', '/api/lookup')[0].headers.get('Authorization')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '학습 카드로 저장' }))
    expect(useStore.getState().screen).toBe('login')
    expect(useStore.getState().afterLogin).toBe('lookup')
    expect(await screen.findByText('로그인하면 카드로 저장해 퀴즈로 복습할 수 있어요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/lookup/save')).toHaveLength(0)
  })

  it('사전에 없는 말: AI 조사 결과(지식DB)는 출처·어감과 함께, 모름이면 저장 불가 + 솔직한 안내', async () => {
    mockApi({ 'GET /api/lookup': (c) => ok(c.url.includes('%EC%95%BC%EB%A5%B4%EB%A0%81') ? RESEARCHED : UNKNOWN) })
    renderApp()
    await lookup('야르렁')
    expect(screen.getByText('AI가 조사한 뜻')).toBeInTheDocument()
    expect(screen.getByText('아침 기상 밈 구호', { selector: '#lookupMeaning' })).toBeInTheDocument()
    expect(screen.getByText(/장난스럽게 깨우는 말/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '나무위키 야르렁' })).toHaveAttribute('href', 'https://namu.wiki/w/야르렁')
    expect(document.querySelector('#lookupOthers')).toBeNull() // '어감' 줄은 비교 카드가 아니다
    expect(screen.getByRole('button', { name: '학습 카드로 저장' })).toBeEnabled()
    await lookup('짜마리타')
    expect(screen.getByRole('alert')).toHaveTextContent('아직 확인된 뜻이 없어요')
    expect(screen.getByText(/오타이거나 아주 새로운 표현/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '학습 카드로 저장' })).toBeDisabled()
    expect(screen.queryByText('커뮤니티에 묻기')).toBeNull() // 커뮤니티 스위치 꺼짐
    expect(screen.queryByText('오늘 학습', { exact: false })).toBeNull() // today 목이 없어도 화면은 멀쩡
  })

  it('빈 입력은 토스트로 안내하고 호출하지 않는다 · 서버 오류는 에러 상자 + 다시 시도', async () => {
    mockApi({ 'GET /api/lookup': () => new Response('x', { status: 500 }) })
    renderApp()
    fireEvent.click(document.querySelector('#btnLookup')!) // 하단 탭에도 '찾기'가 있다
    expect(await screen.findByText('찾을 말을 입력해 주세요')).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/api/lookup')).toHaveLength(0)
    fireEvent.change(screen.getByRole('searchbox', { name: '찾을 말' }), { target: { value: '킵' } })
    fireEvent.click(document.querySelector('#btnLookup')!) // 하단 탭에도 '찾기'가 있다
    expect(await screen.findByRole('button', { name: '다시 시도' })).toBeInTheDocument()
  })
})
