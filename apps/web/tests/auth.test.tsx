import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nav } from '../src/lib/nav'
import { boot } from '../src/lib/boot'
import { useStore } from '../src/store'
import { callsTo, fail, loginAs, ME, mockApi, ok, renderApp, resetAll, TOKENS } from './helpers'

beforeEach(() => resetAll())

const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })

describe('로그인', () => {
  it('이메일 로그인 → 서버 집단 반영 → 원래 가려던 화면으로', async () => {
    mockApi({
      'POST /api/auth/login': () => ok({ user: { ...ME, my: { gen: 'gen50', orgs: ['org_dev'], lang: null } }, tokens: TOKENS }),
      'GET /api/learn/home': () => ok({ org: '', org_label: '우리 조직', done: 0, goal: 5, streak: 7, due: 0, total: 0, learned: 0, mastered: 0, fit: 0, days_left: null, week: [], word: null, courses: [], review_count: 0, exam_ready: false }),
    })
    useStore.setState({ screen: 'login', afterLogin: 'learn', loginNotice: '로그인하면 저장·학습·질문을 쓸 수 있어요' })
    renderApp()
    expect(screen.getByText('로그인하면 저장·학습·질문을 쓸 수 있어요')).toBeInTheDocument()
    fill('이메일', 'me@test.local')
    fill('비밀번호', 'password-1')
    fireEvent.click(screen.getByRole('button', { name: '로그인' }))
    expect(await screen.findByText('0/5 완료 · 연속 7일')).toBeInTheDocument()
    expect(callsTo('POST', '/api/auth/login')[0].body).toEqual({ email: 'me@test.local', password: 'password-1' })
    const st = useStore.getState()
    expect(st.tokens?.access).toBe('acc-1')
    expect(st.me.gen).toBe('gen50') // 서버 쪽 집단을 가져옴
    expect(JSON.parse(localStorage.getItem('alss-auth')!).access).toBe('acc-1') // 자동 로그인 켜짐
  })

  it('비밀번호가 틀리면 안내', async () => {
    mockApi({ 'POST /api/auth/login': () => fail(401, 'INVALID_CREDENTIALS', 'x') })
    useStore.setState({ screen: 'login' })
    renderApp()
    fill('이메일', 'me@test.local')
    fill('비밀번호', 'wrong-pass')
    fireEvent.click(screen.getByRole('button', { name: '로그인' }))
    expect(await screen.findByText('이메일 또는 비밀번호가 맞지 않아요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/auth/refresh')).toHaveLength(0)
  })

  it('카카오: 인가 URL(GET …/url) 501 → 준비 중 안내', async () => {
    mockApi({ 'GET /api/auth/oauth/kakao/url': () => fail(501, 'OAUTH_DISABLED', '설정 안 됨') })
    useStore.setState({ screen: 'login' })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '카카오로 계속하기' }))
    expect(await screen.findByText('아직 준비 중이에요. 이메일로 로그인해 주세요')).toBeInTheDocument()
    expect(callsTo('GET', '/api/auth/oauth/kakao/url')[0].url).toBe(`/api/auth/oauth/kakao/url?redirect_uri=${encodeURIComponent(location.origin + '/oauth/kakao')}`)
  })

  it('Google: 인가 URL을 받으면 공급사로 이동 (돌아올 화면은 sessionStorage에)', async () => {
    const assign = vi.spyOn(nav, 'assign').mockImplementation(() => {})
    mockApi({ 'GET /api/auth/oauth/google/url': () => ok({ url: 'https://accounts.google.com/o/oauth2/auth?state=s1' }) })
    useStore.setState({ screen: 'login', afterLogin: 'learn' })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: 'Google로 계속하기' }))
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://accounts.google.com/o/oauth2/auth?state=s1'))
    expect(JSON.parse(sessionStorage.getItem('alss-oauth-return')!)).toMatchObject({ afterLogin: 'learn', remember: true })
    expect(JSON.parse(sessionStorage.getItem('alss-oauth-state:google')!)).toBe('s1') // 이동 전에 state 보관
  })

  it('비회원이 기한 탭을 누르면 로그인 화면 + 안내, 둘러보기로 문서에 돌아온다 (용어의 학습은 용어 안내)', async () => {
    mockApi({})
    renderApp()
    fireEvent.click(document.querySelector('#tabbar [data-tab="deadlines"]')!)
    expect(await screen.findByText('로그인하면 기한 카드를 저장하고 알림을 받을 수 있어요')).toBeInTheDocument()
    expect(useStore.getState().afterLogin).toBe('deadlines')
    fireEvent.click(screen.getByRole('button', { name: '로그인 없이 둘러보기' }))
    expect(screen.getByRole('heading', { name: '문서' })).toBeInTheDocument()
    // 용어 탭 = 서류 용어 (ADR-016). 그 안의 옵션 모듈 O1(조직 말 학습)은 비회원도 찾기까지, 학습은 로그인
    fireEvent.click(document.querySelector('#tabbar [data-tab="terms"]')!)
    expect(screen.getByRole('heading', { name: '용어' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /조직 말 학습 \(옵션 모듈\)/ }))
    expect(screen.getByRole('heading', { name: '모르는 말 찾기' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: '학습' }))
    expect(await screen.findByText('로그인하면 카드 저장·퀴즈 복습을 쓸 수 있어요')).toBeInTheDocument()
    expect(useStore.getState().afterLogin).toBe('learn')
  })
})

describe('소셜 로그인 콜백 (/oauth/{p}?code&state)', () => {
  it('code·state·redirect_uri를 보내 로그인 → 돌아갈 화면으로 (X-Trial-Token 포함)', async () => {
    sessionStorage.setItem('alss-oauth-return', JSON.stringify({ afterLogin: 'learn', pendingSave: null, remember: false }))
    sessionStorage.setItem('alss-oauth-state:kakao', JSON.stringify('st-1'))
    mockApi({
      'POST /api/auth/oauth/kakao': () => ok({ user: ME, tokens: TOKENS }),
      'GET /api/learn/home': () => ok({ org: '', org_label: '우리 조직', done: 0, goal: 5, streak: 7, due: 0, total: 0, learned: 0, mastered: 0, fit: 0, days_left: null, week: [], word: null, courses: [], review_count: 0, exam_ready: false }),
    })
    window.history.replaceState(null, '', '/oauth/kakao?code=c-1&state=st-1')
    renderApp()
    expect(await screen.findByText('0/5 완료 · 연속 7일')).toBeInTheDocument()
    const [req] = callsTo('POST', '/api/auth/oauth/kakao')
    expect(req.body).toEqual({ code: 'c-1', state: 'st-1', redirect_uri: `${location.origin}/oauth/kakao` })
    expect(req.headers.get('X-Trial-Token')).toBe(useStore.getState().deviceId)
    expect(useStore.getState().tokens?.access).toBe('acc-1')
    expect(JSON.parse(sessionStorage.getItem('alss-auth')!).access).toBe('acc-1') // 자동 로그인 끔 → sessionStorage
    expect(sessionStorage.getItem('alss-oauth-return')).toBeNull()
    expect(sessionStorage.getItem('alss-oauth-state:kakao')).toBeNull() // 한 번 쓰면 지움
    expect(window.location.pathname).toBe('/') // code는 주소창에서 지운다
  })

  it('state 만료(INVALID_TOKEN) · 공급사 실패(OAUTH_FAILED) · 취소', async () => {
    mockApi({ 'POST /api/auth/oauth/google': () => fail(400, 'INVALID_TOKEN', '로그인 요청이 만료됐어요. 다시 시도해 주세요') })
    sessionStorage.setItem('alss-oauth-state:google', JSON.stringify('old'))
    window.history.replaceState(null, '', '/oauth/google?code=c-2&state=old')
    const { unmount } = renderApp()
    expect(await screen.findByText('로그인 요청이 만료됐어요. 다시 시도해 주세요')).toBeInTheDocument()
    expect(useStore.getState().tokens).toBeNull()
    unmount()
    resetAll()
    mockApi({ 'POST /api/auth/oauth/kakao': () => ({ ...fail(401, 'OAUTH_FAILED', '소셜 로그인 인증에 실패했어요'), body: { data: null, error: { code: 'OAUTH_FAILED', message: '소셜 로그인 인증에 실패했어요', hint: '다시 시도하거나 이메일로 로그인해 주세요' } } }) })
    sessionStorage.setItem('alss-oauth-state:kakao', JSON.stringify('s'))
    window.history.replaceState(null, '', '/oauth/kakao?code=c-3&state=s')
    const r2 = renderApp()
    expect(await screen.findByText('소셜 로그인 인증에 실패했어요')).toBeInTheDocument()
    expect(screen.getByText('다시 시도하거나 이메일로 로그인해 주세요')).toBeInTheDocument()
    r2.unmount()
    resetAll()
    mockApi({})
    window.history.replaceState(null, '', '/oauth/kakao?error=access_denied')
    renderApp()
    expect(await screen.findByText('로그인을 취소했어요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/auth/oauth/kakao')).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: '로그인 화면으로' }))
    expect(screen.getByRole('button', { name: '로그인 없이 둘러보기' })).toBeInTheDocument()
  })
})

describe('소셜 로그인 CSRF (state 대조)', () => {
  it('보관한 state와 다르거나 없으면 API를 부르지 않고 안내, 보관값은 지운다', async () => {
    mockApi({ 'POST /api/auth/oauth/kakao': () => ok({ user: ME, tokens: TOKENS }) })
    sessionStorage.setItem('alss-oauth-state:kakao', JSON.stringify('mine'))
    window.history.replaceState(null, '', '/oauth/kakao?code=c-9&state=attacker')
    const r = renderApp()
    expect(await screen.findByText('로그인 요청이 일치하지 않아요. 다시 시도해 주세요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/auth/oauth/kakao')).toHaveLength(0)
    expect(sessionStorage.getItem('alss-oauth-state:kakao')).toBeNull()
    expect(useStore.getState().tokens).toBeNull()
    r.unmount()
    // 보관한 state가 아예 없을 때도 같은 처리
    resetAll()
    mockApi({ 'POST /api/auth/oauth/kakao': () => ok({ user: ME, tokens: TOKENS }) })
    window.history.replaceState(null, '', '/oauth/kakao?code=c-10&state=x')
    renderApp()
    expect(await screen.findByText('로그인 요청이 일치하지 않아요. 다시 시도해 주세요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/auth/oauth/kakao')).toHaveLength(0)
  })
})

describe('회원가입', () => {
  it('필수 약관 전에 누르면 무엇이 빠졌는지 안내 → 가입 → 완료 팝업 + (개발용) 링크 → 인증 화면', async () => {
    mockApi({
      'POST /api/auth/signup': () => ({ status: 201, body: { data: { user: { ...ME, my: { gen: null, orgs: [], lang: null } }, tokens: TOKENS, dev_link: 'http://localhost:5173/verify?token=tok-1' }, error: null } }),
      'PUT /api/me/groups': () => ok(ME),
      'POST /api/auth/verify': () => ok(ME),
    })
    useStore.setState({ screen: 'signup' })
    renderApp()
    fill('이메일', 'new@test.local')
    fill('비밀번호 (8자 이상)', 'short')
    expect(screen.getByText('8자 이상으로 정해 주세요')).toBeInTheDocument()
    fill('비밀번호 (8자 이상)', 'password-1')
    fill('비밀번호 확인', 'password-1')
    const btn = screen.getByRole('button', { name: '인증 메일 보내기' })
    // 아직 가입할 수 없을 때: 버튼을 말없이 죽여 두지 않는다 — 흐리게만 하고, 누르면 무엇이 빠졌는지 알려 준다
    expect(btn).toBeEnabled()
    expect(btn).toHaveAttribute('data-ready', 'false')
    fireEvent.click(btn)
    expect(await screen.findByText('필수 약관에 동의해 주세요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/auth/signup')).toHaveLength(0)
    fireEvent.click(screen.getByLabelText(/서비스 이용약관/))
    expect(btn).toHaveAttribute('data-ready', 'false')
    fireEvent.click(screen.getByLabelText('전체 동의'))
    expect(btn).toHaveAttribute('data-ready', 'true')
    fireEvent.click(btn)
    const pop = await screen.findByRole('dialog', { name: '가입 완료' })
    expect(pop).toHaveTextContent('알쓸말에 오신 것을 환영해요. 이제 받은 서류를 넣어 볼까요?')
    expect(callsTo('POST', '/api/auth/signup')[0].body).toMatchObject({ email: 'new@test.local', agree_terms: true, agree_marketing: true })
    expect(callsTo('POST', '/api/auth/signup')[0].headers.get('X-Trial-Token')).toBe(useStore.getState().deviceId) // 체험 번역을 계정으로
    // 로그인 전에 고른 집단을 새 계정에 올린다
    await waitFor(() => expect(callsTo('PUT', '/api/me/groups')).toHaveLength(1))
    expect(callsTo('PUT', '/api/me/groups')[0].body).toEqual({ my: { gen: 'gen20', orgs: ['org_new'] }, target: { gen: 'gen50', orgs: [], lang: null } }) // 이전 조직은 선택 (ADR-011)
    fireEvent.click(screen.getByText('(개발용) 인증 링크 열기'))
    expect(await screen.findByText('이메일 인증이 끝났어요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/auth/verify')[0].body).toEqual({ token: 'tok-1' })
  })

  it('이미 가입한 이메일', async () => {
    mockApi({ 'POST /api/auth/signup': () => fail(409, 'EMAIL_TAKEN', 'x') })
    useStore.setState({ screen: 'signup' })
    renderApp()
    fill('이메일', 'me@test.local')
    fill('비밀번호 (8자 이상)', 'password-1')
    fill('비밀번호 확인', 'password-1')
    fireEvent.click(screen.getByLabelText('전체 동의'))
    fireEvent.click(screen.getByRole('button', { name: '인증 메일 보내기' }))
    expect(await screen.findByText('이미 가입한 이메일이에요. 로그인해 주세요')).toBeInTheDocument()
  })
})

describe('비밀번호 찾기·재설정·딥 링크', () => {
  it('찾기 → 메일 안내 + 개발용 링크 → 재설정 → 로그인됨', async () => {
    mockApi({
      'POST /api/auth/password/forgot': () => ok({ ok: true, dev_link: 'http://localhost:5173/reset?token=rt-1' }),
      'POST /api/auth/password/reset': () => ok({ user: ME, tokens: TOKENS }),
    })
    useStore.setState({ screen: 'forgot' })
    renderApp()
    fill('이메일', 'me@test.local')
    fireEvent.click(screen.getByRole('button', { name: '재설정 메일 보내기' }))
    fireEvent.click(await screen.findByText('(개발용) 재설정 링크 열기'))
    fill('새 비밀번호 (8자 이상)', 'new-password')
    fill('비밀번호 확인', 'new-password')
    fireEvent.click(screen.getByRole('button', { name: '비밀번호 바꾸기' }))
    expect(await screen.findByRole('heading', { name: '문서' })).toBeInTheDocument() // 로그인 뒤 첫 화면 = 문서 (ADR-015)
    expect(callsTo('POST', '/api/auth/password/reset')[0].body).toEqual({ token: 'rt-1', password: 'new-password' })
    expect(useStore.getState().tokens?.access).toBe('acc-1')
  })

  it('딥 링크 /verify?token= · /admin/verify 로 첫 화면을 정한다', async () => {
    mockApi({ 'POST /api/auth/verify': () => fail(400, 'INVALID_TOKEN', '만료') })
    window.history.replaceState(null, '', '/verify?token=bad')
    renderApp()
    expect(await screen.findByText('링크가 만료됐거나 이미 쓰였어요.')).toBeInTheDocument()
    expect(window.location.pathname).toBe('/') // 토큰은 주소창에서 지운다
    window.history.replaceState(null, '', '/admin/verify')
    loginAs()
    act(() => boot())
    expect(useStore.getState().screen).toBe('admin-verify')
    window.history.replaceState(null, '', '/')
  })

  it('설정 → 로그아웃: POST /auth/logout, 토큰 삭제, 로그인 화면', async () => {
    loginAs({ screen: 'settings' })
    mockApi({ 'POST /api/auth/logout': () => ok({ ok: true }) })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '로그아웃' }))
    await waitFor(() => expect(useStore.getState().screen).toBe('login'))
    expect(callsTo('POST', '/api/auth/logout')[0].headers.get('Authorization')).toBe('Bearer acc-1')
    expect(useStore.getState().tokens).toBeNull()
    expect(localStorage.getItem('alss-auth')).toBeNull()
  })
})
