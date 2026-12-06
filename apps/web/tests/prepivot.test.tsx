// 기본 빌드(기능 스위치 `o1` 꺼짐)에는 피벗 전의 것이 어디에도 보이지 않는다 (ADR-016):
// 조직·세대 고르기, 조직 말 학습(찾기·학습·사전), 레벨·채택·질문함, 학습 알림, 옛 데모 대본.
// 용어 탭 자체는 tests/terms.test.tsx 가 본다 — 여기서는 그 밖의 화면과 옛 화면으로 가는 길.
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { startDemo } from '../src/lib/demo'
import { features } from '../src/lib/features'
import { O1_SCREENS, useStore, type Screen } from '../src/store'
import { DOC, DOC_TERMS, GLOSSARY, HOME_A, MY_TERMS, SAMPLES, SAVED_DOC } from './docFixtures'
import { callsTo, loginAs, ME, mockApi, ok, renderApp, resetAll, TOKENS } from './helpers'

/** 피벗 전 제품의 낱말 — 화면에 보이면 안 된다 */
const OLD = /조직|온보딩|합류|개발팀|이직|신입|학습|퀴즈|세대|아는 척|복습|레벨|채택|네이티브|신조어|커뮤니티|Slang|집단|질문함|연속일/
const shown = () => (document.body.textContent ?? '') + [...document.querySelectorAll('[aria-label]')].map((e) => e.getAttribute('aria-label')).join(' ')

const routes = {
  'GET /api/docs/glossary': () => ok(GLOSSARY),
  'GET /api/docs/samples': () => ok(SAMPLES),
  'GET /api/deadlines': () => ok(HOME_A),
  'GET /api/docs/terms': () => ok(MY_TERMS),
  'GET /api/docs': () => ok([]),
}

beforeEach(() => {
  resetAll({ screen: 'docs', onboarded: false })
  features.o1 = false // 제품의 기본 상태
})
afterEach(() => {
  features.o1 = true
  vi.useRealTimers()
})

describe('기본 빌드: 피벗 전 문구가 없다', () => {
  it('시작 화면 — 조직 말 학습 안내는 기능 스위치가 켜진 빌드에서만', async () => {
    mockApi(routes)
    useStore.setState({ tokens: null, started: false, segment: '', screen: 'start' })
    const { unmount } = renderApp()
    expect(await screen.findByRole('heading', { name: '어떤 서류를 읽으시나요?' })).toBeInTheDocument()
    expect(screen.getByText(/전문 자문·대행이 아니에요/)).toBeInTheDocument()
    expect(shown()).not.toMatch(OLD)
    unmount()
    features.o1 = true
    renderApp()
    expect(await screen.findByText(/조직 말 학습\(용어\)은 무료 옵션으로 계속 쓸 수 있어요/)).toBeInTheDocument()
  })

  it('로그인·회원가입 화면 — 한 줄 소개는 스플래시와 같은 말', async () => {
    mockApi(routes)
    useStore.setState({ tokens: null, screen: 'login' })
    renderApp()
    expect(await screen.findByText('받은 서류, 위험과 기한까지 읽기')).toBeInTheDocument()
    expect(shown()).not.toMatch(OLD)
    fireEvent.click(screen.getByRole('button', { name: '회원가입' }))
    expect(await screen.findByRole('heading', { name: '회원가입' })).toBeInTheDocument()
    expect(shown()).not.toMatch(OLD)
  })

  it('설정과 요금 안내', async () => {
    mockApi(routes)
    loginAs()
    useStore.setState({ screen: 'settings' })
    renderApp()
    expect(await screen.findByRole('heading', { name: '설정' })).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: /^알림/ }))
    expect(await screen.findByText('기한 알림 (D-7 · D-3 · D-1 · 당일)')).toBeInTheDocument()
    expect(shown()).not.toMatch(OLD)
    fireEvent.click(screen.getByRole('button', { name: /요금 안내/ }))
    const sheet = await screen.findByRole('dialog', { name: '요금 안내 (준비 중)' })
    expect(within(sheet).getByText(/아직 결제는 없어요/)).toBeInTheDocument()
    expect(sheet.textContent).not.toMatch(OLD)
  })

  it('마이페이지 — 내 정보(닉네임·이메일)와 기한·시즌 알림만. 조직·학습·레벨과 그쪽 알림은 없다', async () => {
    const at = '2026-11-25T01:00:00Z'
    mockApi({
      ...routes,
      'GET /api/notifications': () =>
        ok([
          { id: 5, kind: 'season', body: '11월 신고 시즌: 종합소득세 중간예납 D-5', ref: {}, read: false, created_at: at },
          { id: 4, kind: 'deadline', body: '전입신고 D-3 · 11/28까지', ref: { deadline_id: 11 }, read: false, created_at: at },
          { id: 3, kind: 'learn', body: '오늘의 학습 카드 3장이 기다리고 있어요', ref: { due: 3 }, read: false, created_at: at },
          { id: 2, kind: 'answer', body: '내 질문에 답변이 도착했어요', ref: { question_id: 55 }, read: false, created_at: at },
          { id: 1, kind: 'adopted', body: '답변이 채택됐어요 (+10점)', ref: { question_id: 55 }, read: true, created_at: at },
        ]),
      'POST /api/notifications/4/read': () => ok({ ok: true }),
    })
    loginAs()
    useStore.setState({ screen: 'mypage' })
    renderApp()
    expect(await screen.findByText('민지')).toBeInTheDocument()
    expect(document.getElementById('mySub')).toHaveTextContent('me@test.local')
    expect(await screen.findByText('전입신고 D-3 · 11/28까지')).toBeInTheDocument()
    expect(screen.getByText('11월 신고 시즌: 종합소득세 중간예납 D-5')).toBeInTheDocument()
    expect(document.querySelectorAll('#notis .noti')).toHaveLength(2)
    expect(document.querySelector('#mypage .stats')).toBeNull() // 저장·연속일·채택 숫자
    expect(screen.queryByRole('button', { name: /우리 조직|오늘의 학습|질문함|단어 검증|인증 퀴즈/ })).toBeNull()
    expect(shown()).not.toMatch(OLD)
    fireEvent.click(screen.getByText('전입신고 D-3 · 11/28까지'))
    await waitFor(() => expect(callsTo('POST', '/api/notifications/4/read')).toHaveLength(1))
    expect(useStore.getState().screen).toBe('mypage') // 질문 화면(커뮤니티)으로 넘어가지 않는다
  })
})

describe('기본 빌드: 옛 화면으로는 어떤 길로도 가지 않는다', () => {
  it('go() — 조직 고르기·찾기·학습·사전·커뮤니티 화면은 용어 탭으로 바뀐다 (스위치를 켜면 간다)', () => {
    expect(O1_SCREENS).toEqual(expect.arrayContaining(['onboarding-1', 'onboarding-2', 'lookup', 'translate', 'context', 'learn', 'dictionary', 'community-ask', 'community-answer', 'inbox', 'quiz', 'admin-verify']))
    for (const target of O1_SCREENS) {
      useStore.getState().go('docs')
      useStore.getState().go(target)
      expect(useStore.getState().screen, target).toBe('terms')
    }
    for (const target of ['docs', 'doc-new', 'deadlines', 'terms', 'settings', 'mypage', 'login', 'signup', 'start'] as Screen[]) {
      useStore.getState().go(target)
      expect(useStore.getState().screen).toBe(target)
    }
    features.o1 = true
    for (const target of O1_SCREENS) {
      useStore.getState().go(target)
      expect(useStore.getState().screen).toBe(target)
    }
    useStore.setState({ o1: false }) // 스위치가 켜진 빌드에서 사용자가 끈 경우도 같다
    useStore.getState().go('learn')
    expect(useStore.getState().screen).toBe('terms')
  })

  it('로그인 뒤에 가려던 곳이 옛 화면이어도 용어 탭으로', () => {
    useStore.setState({ tokens: null })
    useStore.getState().requireLogin('learn')
    expect(useStore.getState().screen).toBe('login')
    expect(useStore.getState().loginNotice).toBe('로그인하면 기한 카드를 저장하고 알림을 받을 수 있어요') // '카드 저장·퀴즈 복습' 안내가 아니다
    loginAs()
    useStore.getState().finishLogin()
    expect(useStore.getState().screen).toBe('terms')
  })

  it('옛 화면의 주소로 들어와도(/admin/verify) 조직 말 화면이 그려지지 않는다', async () => {
    mockApi(routes)
    useStore.setState({ tokens: null })
    renderApp()
    act(() => useStore.getState().go('admin-verify'))
    expect(await screen.findByRole('heading', { name: '용어' })).toBeInTheDocument()
    act(() => useStore.getState().go('onboarding-1'))
    expect(screen.queryByRole('heading', { name: '어느 조직에 새로 합류하셨나요?' })).toBeNull()
    expect(shown()).not.toMatch(OLD)
  })
})

describe('데모 자동 재생 — 문서 읽기 흐름 (프로토타입 v3 와 같은 순서)', () => {
  const O1 = new Set<Screen>(O1_SCREENS)
  async function play() {
    vi.useFakeTimers()
    const visited: Screen[] = []
    const texts: string[] = []
    const unsub = useStore.subscribe((s) => {
      if (visited[visited.length - 1] !== s.screen) visited.push(s.screen)
    })
    let finished = false
    const h = startDemo(() => undefined)
    void h.done.then(() => (finished = true))
    for (let i = 0; i < 600 && !finished; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(200)
      })
      texts.push(shown())
    }
    unsub()
    vi.useRealTimers()
    return { visited, finished, text: texts.join('\n') }
  }

  it('비회원: 데모 계정으로 시작 → 예시 서류 점검 → 용어 → 기한 → 용어 탭, 끝나면 원래 상태로', async () => {
    mockApi({
      ...routes,
      'POST /api/auth/signup': () => ({ status: 201, body: { data: { user: { ...ME, nickname: '데모', my: { gen: null, orgs: [], lang: null }, segment: null }, tokens: TOKENS, dev_link: null }, error: null } }),
      'PATCH /api/me/settings': () => ok(ME),
      'POST /api/docs/analyze': () => ok({ ...SAVED_DOC, id: 77, terms: DOC_TERMS }),
    })
    useStore.setState({ tokens: null, started: false, segment: '', screen: 'splash' })
    renderApp()
    const { visited, finished, text } = await play()
    expect(finished).toBe(true)
    const order = ['splash', 'start', 'docs', 'doc', 'deadlines', 'terms', 'docs'] as Screen[]
    expect(visited.filter((s, i) => i === 0 || s !== visited[i - 1])).toEqual(order)
    expect(visited.some((s) => O1.has(s))).toBe(false)
    expect(text).not.toMatch(OLD)
    expect(text).toContain('이번 주 처리할 기한 2건') // 기한 탭을 거쳤다
    expect(text).toContain('내 서류에서는') // 용어 시트: 그 말이 적힌 문장
    expect(useStore.getState().caption).toBe('알쓸말 · 받은 서류, 위험과 기한까지 읽기')
    // 끝나면 데모 계정에서 나오고, 고르지 않았던 시작 화면 상태로 돌아온다
    expect(useStore.getState()).toMatchObject({ tokens: null, started: false, segment: '', doc: null, autoplay: false })
    expect(callsTo('POST', '/api/auth/signup')).toHaveLength(1)
    expect(callsTo('PUT', '/api/me/groups')).toHaveLength(0) // 조직·세대를 올리지 않는다
    expect(callsTo('DELETE', '/api/docs/77')).toHaveLength(0) // 일회 계정의 서류는 계정과 함께 버려진다
  })

  it('내 계정으로 돌리면: 데모가 넣은 예시 서류를 지우고 설정(읽는 서류)을 되돌린다', async () => {
    mockApi({
      ...routes,
      'PATCH /api/me/settings': () => ok(ME),
      'POST /api/docs/analyze': () => ok({ ...DOC, id: 78, saved: true, terms: DOC_TERMS }),
      'DELETE /api/docs/78': () => ok({ ok: true }),
    })
    loginAs()
    useStore.setState({ segment: 'B', started: true, screen: 'docs' })
    renderApp()
    const { visited, finished } = await play()
    expect(finished).toBe(true)
    expect(visited).toEqual(expect.arrayContaining(['start', 'doc', 'deadlines', 'terms']))
    expect(visited.some((s) => O1.has(s))).toBe(false)
    expect(callsTo('POST', '/api/auth/signup')).toHaveLength(0)
    expect(callsTo('DELETE', '/api/docs/78')).toHaveLength(1)
    expect(useStore.getState()).toMatchObject({ segment: 'B', started: true, doc: null })
    expect(useStore.getState().tokens).not.toBeNull()
    const patches = callsTo('PATCH', '/api/me/settings').map((c) => (c.body as { segment?: string }).segment)
    expect(patches[0]).toBe('A') // 데모가 임차인으로 골랐다
    expect(patches[patches.length - 1]).toBe('B') // 끝나면 원래 고른 것으로
  })
})
