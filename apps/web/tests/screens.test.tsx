import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { features } from '../src/lib/features'
import { useStore } from '../src/store'
import { calls, callsTo, fail, GROUPS, loginAs, ME, mockApi, ok, renderApp, resetAll } from './helpers'

beforeEach(() => {
  resetAll()
  loginAs()
})

const CARDS = [
  {
    id: 1, kind: 'word', label: '단어 카드 · 20대 말 → 50대 말', front: '찢었다', meaning: '압도적으로 잘했다', question: '50대 말로는?',
    options: [{ text: '물이 올랐다', correct: true }, { text: '큰일 났다', correct: false }], explanation: "이 뜻은 아니에요 → ‘큰일 났다’는 걱정의 말", seed: true,
  },
  {
    id: 2, kind: 'sentence', label: '문장 카드 · 20대 말 → 50대 말', front: '폼 미쳤다', meaning: '', question: '50대 말로는?',
    options: [{ text: '오늘 날아다니네', correct: true }, { text: '피곤하네', correct: false }], explanation: '', seed: true,
  },
]

const CONTEXT = {
  comparisons: [
    { group: 'org_dev', verdict: '사실상 거절', detail: '', basis: '사전', polarity: -1, role: 'now' },
    { group: 'org_new', verdict: '진짜 검토', detail: '', basis: '추정', polarity: 1, role: 'prev' },
  ],
  recommendation: { say: '언제까지 결정되는지 여쭤봐도 될까요?', why: '참고용' },
  chips: { relation: '미지정', situation: '미지정', mood: '미지정' },
}

const QUESTION = {
  id: 55, text: "'럭키비키'가 뭐예요? 팀 단톡에서 나왔어요", term: '럭키비키', target_group: 'gen20', status: 'open',
  ai_answer: { known: true, meaning: '안 좋은 일도 긍정으로 해석하는 밈', origin: '2024 신조어', as_my_group: '전화위복이네', confidence: 0.4, label: '낮음' },
  in_dictionary: null, is_mine: true, created_at: '2026-10-16T10:00:00Z', answers: [] as unknown[],
}
const ANSWER = {
  id: 81, text: "맞아요. 50대 말로는 '전화위복이네' 느낌.", answerer: { nickname: '민수', level: 3, certified: true, team: false },
  adopted: false, created_at: '2026-10-16T10:05:00Z', is_mine: false, can_adopt: true, can_report: true,
}

describe('스플래시·온보딩', () => {
  it('스플래시 1.2초 → 시작(세그먼트·언어·수준) → 문서 화면 (11주차 피벗)', async () => {
    useStore.setState({ tokens: null, screen: 'splash', started: false, segment: '', onboarded: false })
    mockApi({ 'GET /api/docs/samples': () => ok([]) })
    renderApp()
    expect(screen.getByText('받은 서류, 위험과 기한까지 읽기')).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: '어떤 서류를 읽으시나요?' }, { timeout: 3000 })).toBeInTheDocument()
    // 맨 위에 언어 고르기 · 물음 하나와 고르기 둘 — 설명글과 안에서 쓰는 기호(A·B)는 없다
    expect(document.querySelector('#start .lead')).toBeNull()
    expect(document.getElementById('start')!.textContent).not.toMatch(/임차인|사업주| A | B /)
    const langs = within(screen.getByRole('radiogroup', { name: '언어 · Language' }))
    expect(langs.getAllByRole('radio').map((r) => r.textContent)).toEqual(['한국어', 'English', '中文', 'Tiếng Việt', '日本語'])
    expect(langs.getByRole('radio', { name: '한국어' })).toHaveAttribute('aria-checked', 'true') // 기기 언어(ko-KR)
    expect([...document.querySelectorAll('#startSegs .segcard b')].map((b) => b.textContent)).toEqual(['집 계약 서류', '일·사업 서류'])
    expect(document.getElementById('startWhy')).toHaveTextContent('설정에서 바꿀 수 있어요')
    expect(screen.queryByRole('button', { name: /설명 언어 · 수준/ })).toBeNull() // 수준은 여기서 묻지 않는다
    // 고르지 않고 '시작하기'를 누르면: 아무 일도 없는 것처럼 두지 않고 무엇을 골라야 하는지 알려 준다
    const start = screen.getByRole('button', { name: '시작하기' })
    expect(start).toBeEnabled()
    expect(start).toHaveAttribute('data-ready', 'false')
    expect(screen.queryByRole('alert')).toBeNull()
    fireEvent.click(start)
    expect(screen.getByRole('alert')).toHaveTextContent('읽는 서류를 먼저 골라 주세요')
    expect(useStore.getState()).toMatchObject({ screen: 'start', started: false })
    expect(document.getElementById('startSegs')).toHaveClass('missing')
    expect(document.getElementById('startSegs')!.parentElement).toHaveClass('nudge') // 고를 곳을 짚는다 (다시 그려져도 남아 있어야 한다)
    expect(document.activeElement).toHaveAttribute('data-segment', 'A') // 고를 곳으로 데려간다
    fireEvent.click(screen.getByRole('radio', { name: /일·사업 서류/ }))
    expect(screen.queryByRole('alert')).toBeNull()
    expect(document.getElementById('startSegs')).not.toHaveClass('missing')
    expect(start).toHaveAttribute('data-ready', 'true')
    // 다른 언어를 고르면 화면의 틀도 그 자리에서 바뀐다 (영어 사전 — 中文·Tiếng Việt·日本語는 설명만 그 언어, 틀은 영어)
    fireEvent.click(langs.getByRole('radio', { name: 'Tiếng Việt' }))
    expect(await screen.findByRole('heading', { name: 'What kind of documents do you have?' })).toBeInTheDocument()
    expect(start).toHaveTextContent('Start')
    expect(document.documentElement.lang).toBe('en')
    expect(langs.getByRole('radio', { name: 'Tiếng Việt' })).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(start)
    expect(useStore.getState()).toMatchObject({ screen: 'docs', segment: 'B', docLang: 'vi', docLevel: 'easy', started: true })
    expect(JSON.parse(localStorage.getItem('alss-session')!)).toMatchObject({ segment: 'B', started: true, docLang: 'vi' })
    expect(await screen.findByRole('heading', { name: 'Documents' })).toBeInTheDocument()
    expect(callsTo('PATCH', '/api/me/settings')).toHaveLength(0) // 비회원: 이 기기에만
  })

  it('옵션 모듈 O1 을 켠 빌드: 용어 탭 안의 "조직 말 학습" → 조직 온보딩 1 → 2(이전 조직은 선택) → 찾기', async () => {
    useStore.setState({ tokens: null, screen: 'docs', onboarded: false })
    mockApi({ 'GET /api/docs/samples': () => ok([]) })
    renderApp()
    fireEvent.click(document.querySelector('#tabbar [data-tab="terms"]')!)
    expect(await screen.findByRole('heading', { name: '용어' })).toBeInTheDocument() // 용어 탭 = 서류 용어 (ADR-016)
    fireEvent.click(screen.getByRole('button', { name: /조직 말 학습 \(옵션 모듈\)/ }))
    expect(await screen.findByRole('heading', { name: '어느 조직에 새로 합류하셨나요?' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: '50대+' }))
    fireEvent.click(screen.getByRole('radio', { name: '개발팀' })) // 조직은 하나만 (ADR-011)
    fireEvent.click(screen.getByRole('button', { name: '다음' }))
    expect(screen.getByRole('heading', { name: '이전엔 어디 계셨나요?' })).toBeInTheDocument()
    expect(useStore.getState().me).toEqual({ gen: 'gen50', orgs: ['org_dev'] })
    expect(screen.queryByRole('button', { name: '개발팀' })).toBeNull() // 우리 조직은 비교 대상에서 빠진다
    expect(screen.queryByRole('radio', { name: 'English (Gen Z)' })).toBeNull() // 외국어 스위치 꺼짐
    fireEvent.click(screen.getByRole('button', { name: '건너뛰기' }))
    expect(useStore.getState().screen).toBe('lookup')
    expect(useStore.getState().you.orgs).toEqual([])
  })
})

const HOME_TODAY = {
  org: 'org_dev', org_label: '개발팀', done: 0, goal: 3, streak: 6, due: 2, total: 100, learned: 0, mastered: 0, fit: 0, days_left: null,
  week: ['월', '화', '수', '목', '금', '토', '일'].map((day, i) => ({ day, date: `2026-10-2${i}`, done: false, today: i === 6 })),
  word: null, courses: [], review_count: 0, exam_ready: false,
}

describe('학습', () => {
  it('학습 홈 → 오늘의 카드 → 오답(복습 기록 false) → 정답, done/streak는 서버 응답으로', async () => {
    mockApi({
      'GET /api/learn/home': () => ok(HOME_TODAY),
      'POST /api/learn/session': () => ok({ mode: 'today', title: '오늘의 카드', course: null, cards: CARDS }),
      'POST /api/cards/1/review': () => ok({ next_due: '2026-10-17T00:00:00Z', score_delta: 0, done: 1, streak: 7 }),
    })
    useStore.setState({ screen: 'learn' })
    renderApp()
    expect(await screen.findByText('오늘의 카드 풀기 · 2장')).toBeInTheDocument()
    expect(screen.getByText('0/3 완료 · 연속 6일')).toBeInTheDocument() // 일일 목표는 서버 goal
    fireEvent.click(document.querySelector('#btnToday')!)
    expect(await screen.findByText('찢었다')).toBeInTheDocument()
    expect(callsTo('POST', '/api/learn/session')[0].body).toEqual({ mode: 'today', size: 8 })
    expect(screen.getByRole('heading', { name: '오늘의 카드' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '큰일 났다' }))
    expect(screen.getByText("이 뜻은 아니에요 → ‘큰일 났다’는 걱정의 말")).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '물이 올랐다' }))
    expect(screen.getByText('정답! 이 카드는 내일 다시 나와요')).toBeInTheDocument()
    expect(await screen.findByText('1/3 완료 · 연속 7일')).toBeInTheDocument()
    expect(callsTo('POST', '/api/cards/1/review')).toHaveLength(1)
    expect(callsTo('POST', '/api/cards/1/review')[0].body).toEqual({ correct: false })
    fireEvent.click(screen.getByRole('button', { name: '다음 카드' }))
    expect(screen.getByText('폼 미쳤다', { selector: '#flashWord' })).toBeInTheDocument()
  })

  it('오늘 카드를 다 풀었으면 코스로 안내, 조직이 없으면 온보딩으로', async () => {
    mockApi({ 'GET /api/learn/home': () => ok({ ...HOME_TODAY, due: 0 }) })
    useStore.setState({ screen: 'learn' })
    const { unmount } = renderApp()
    expect(await screen.findByText('오늘 카드는 다 풀었어요 · 코스에서 더 배우기')).toBeInTheDocument()
    unmount()
    resetAll({ screen: 'learn' })
    loginAs()
    mockApi({ 'GET /api/learn/home': () => ok({ ...HOME_TODAY, org: '', org_label: '우리 조직', courses: [], total: 0 }) })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '우리 조직 고르기' }))
    expect(useStore.getState().screen).toBe('onboarding-1')
  })
})

describe('사전', () => {
  it('목록·내 저장·검증 수, 집단 필터, 상세 시트(집단별 뜻·대응·예문)', async () => {
    mockApi({
      'GET /api/dict': () =>
        ok([
          { term_id: 9, term: '럭키비키', meaning: '그래도 다행', group: 'gen20', status: 'ai_candidate' },
          { term_id: 1, term: '폼 미쳤다', meaning: '실력·상태가 최고조다', group: 'gen20', status: 'verified' },
        ]),
      'GET /api/dict/1': () =>
        ok({
          term_id: 1, term: '폼 미쳤다', variants: ['폼미쳤다'], lang: 'ko', status: 'verified',
          senses: [{ id: 3, group: 'gen20', meaning: '실력·상태가 최고조다', register: '칭찬', polarity: 1, verified: true, equivalents: [{ group: 'gen50', phrase: '물이 올랐다' }], examples: [{ text: '오늘 폼 미쳤다', situation: '회의 후' }] }],
        }),
    })
    useStore.setState({ screen: 'dictionary' })
    renderApp()
    expect(await screen.findByText('폼 미쳤다')).toBeInTheDocument()
    expect(screen.getByText('내 저장')).toBeInTheDocument()
    expect(screen.getByText('1', { selector: '#dictCount' })).toBeInTheDocument()
    fireEvent.click(within(document.querySelector('#dictFilter')!).getByRole('radio', { name: '개발팀' }))
    await waitFor(() => expect(callsTo('GET', '/api/dict').some((c) => c.url.includes('group=org_dev'))).toBe(true))
    fireEvent.click(await screen.findByRole('button', { name: '폼 미쳤다 자세히 보기' }))
    const sheet = await screen.findByRole('dialog', { name: '폼 미쳤다' })
    expect(await within(sheet).findByText('물이 올랐다')).toBeInTheDocument()
    expect(within(sheet).getByText(/오늘 폼 미쳤다/)).toBeInTheDocument()
    expect(within(sheet).getByText('검증됨')).toBeInTheDocument()
  })

  it('검색어는 q로 보낸다', async () => {
    mockApi({ 'GET /api/dict': () => ok([]) })
    useStore.setState({ screen: 'dictionary' })
    renderApp()
    await act(async () => {
      fireEvent.change(screen.getByRole('searchbox', { name: '사전 검색' }), { target: { value: '폼' } })
      await new Promise((r) => setTimeout(r, 300))
    })
    expect(calls.some((c) => c.url.includes('q=%ED%8F%BC'))).toBe(true)
    expect(await screen.findByText('신입/이직 사전엔 아직 없는 말이에요.')).toBeInTheDocument()
    expect(calls.some((c) => c.url.includes('group=org_new') && c.url.includes('safe=true'))).toBe(true) // 기본 필터 = 우리 조직 (ADR-011)
    expect(screen.getByRole('button', { name: '모르는 말 찾기' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '전체 집단에서 보기' }))
    await waitFor(() => expect(calls.some((c) => c.path === '/api/dict' && !c.url.includes('group=org'))).toBe(true))
    expect(await screen.findByText('아직 없는 말이에요. 찾기에서 검색하면 AI가 조사해요.')).toBeInTheDocument()
  })
})

describe('해설', () => {
  it('비교 카드 + 추천 대응, 칩을 누르면 추천 문장만 다시 받는다', async () => {
    let n = 0
    mockApi({
      'POST /api/context': (c) => {
        n++
        const b = c.body as { relation?: string }
        return b.relation
          ? ok({ ...CONTEXT, comparisons: [], recommendation: { say: '예산은 언제쯤 결정될까요?', why: '팀장→팀원' }, chips: { relation: '팀장→팀원', situation: '미지정', mood: '미지정' } })
          : ok(CONTEXT)
      },
    })
    useStore.setState({ screen: 'context', you: { gen: 'gen50', orgs: ['org_dev'], lang: 'lang_ko' } })
    renderApp()
    expect(await screen.findByText('사실상 거절')).toBeInTheDocument()
    expect(screen.getByText('“언제까지 결정되는지 여쭤봐도 될까요?”')).toBeInTheDocument()
    expect(callsTo('POST', '/api/context')[0].body).toMatchObject({ text: '검토해 보겠습니다.', src_group_ids: [1, 4], tgt_group_ids: [2, 3] })
    fireEvent.click(screen.getByRole('button', { name: /관계: 미지정/ }))
    expect(await screen.findByText('“예산은 언제쯤 결정될까요?”')).toBeInTheDocument()
    expect(callsTo('POST', '/api/context')[1].body).toMatchObject({ relation: '팀장→팀원', situation: null, mood: null })
    expect(screen.getByText('사실상 거절')).toBeInTheDocument() // 비교 카드는 그대로
    expect(screen.getByRole('button', { name: /관계: 팀장→팀원/ })).toBeInTheDocument()
    expect(n).toBe(2)
  })

  it('해설 로딩 중에 다른 문장으로 오면 새 문장으로 다시 요청하고 옛 결과는 버린다', async () => {
    const bodies: string[] = []
    let releaseFirst: () => void = () => {}
    mockApi({
      'POST /api/context': (c) => {
        const text = (c.body as { text: string }).text
        bodies.push(text)
        const res = (verdict: string) => ok({ ...CONTEXT, comparisons: [{ ...CONTEXT.comparisons[0], verdict }] })
        if (bodies.length === 1) return new Promise((r) => (releaseFirst = () => r(res('옛 결과'))))
        return res('새 결과')
      },
    })
    useStore.setState({ screen: 'context', you: { gen: 'gen50', orgs: ['org_dev'], lang: 'lang_ko' } })
    renderApp()
    await waitFor(() => expect(bodies).toEqual(['검토해 보겠습니다.']))
    act(() => useStore.getState().openContext('폼 미쳤다 ㅋㅋ', 'tr_1'))
    await waitFor(() => expect(bodies).toEqual(['검토해 보겠습니다.', '폼 미쳤다 ㅋㅋ']))
    expect(await screen.findByText('새 결과')).toBeInTheDocument()
    await act(async () => releaseFirst())
    expect(screen.queryByText('옛 결과')).toBeNull()
  })
})

describe('커뮤니티', () => {
  it('질문 보내기 → 답변 화면: AI 잠정 답변(확신도 낮음) + 인증 회원이 확인 중…', async () => {
    mockApi({
      'POST /api/community/questions': () => ({ status: 201, body: { data: QUESTION, error: null } }),
      'GET /api/community/questions/55': () => ok(QUESTION),
    })
    useStore.setState({ screen: 'community-ask' })
    renderApp()
    fireEvent.click(await screen.findByRole('radio', { name: '20대' }))
    expect(screen.getByText('이름·대화 원문은 보내지 않아요. 문장 한 줄만 공유됩니다.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '질문 보내기' }))
    expect(await screen.findByText(/확신도 낮음/)).toBeInTheDocument()
    expect(screen.getByText(/안 좋은 일도 긍정으로 해석하는 밈/)).toBeInTheDocument()
    expect(screen.getByText('인증 회원이 확인 중…')).toBeInTheDocument()
    expect(callsTo('POST', '/api/community/questions')[0].body).toEqual({ text: "'럭키비키'가 뭐예요? 팀 단톡에서 나왔어요", target_group_id: 1, anonymous: true })
  })

  it('답변이 오면 채택 (+보상) → 채택됨, 사전 갱신', async () => {
    mockApi({
      'GET /api/community/questions/55': () => ok({ ...QUESTION, status: 'answered', answers: [ANSWER] }),
      'POST /api/community/answers/81/adopt': () => ok({ answer: { ...ANSWER, adopted: true, can_adopt: false }, dictionary_entry_id: 12, reward: 10 }),
    })
    useStore.setState({ screen: 'community-answer', questionId: 55 })
    renderApp()
    expect(await screen.findByText('20대 네이티브 Lv.3')).toBeInTheDocument()
    expect(screen.getByText('검증됨')).toBeInTheDocument()
    expect(screen.queryByText('인증 전')).toBeNull()
    expect(screen.getByRole('button', { name: '신고' })).toBeInTheDocument() // 질문자는 신고 가능
    fireEvent.click(screen.getByRole('button', { name: '채택 (+보상)' }))
    const card = document.querySelector('[data-answer="81"]') as HTMLElement
    expect(await within(card).findByText('채택됨')).toBeInTheDocument()
    expect(screen.getByText('채택했어요 · 사전에 반영됩니다 · 보상 +10')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '채택 (+보상)' })).toBeNull()
  })

  it('받은 질문에 답변: 레벨 미달(NOT_ELIGIBLE_ANSWERER) → 인증 퀴즈 → 통과', async () => {
    mockApi({
      'GET /api/community/questions/55': () => ok({ ...QUESTION, is_mine: false }),
      'POST /api/community/questions/55/answers': () => fail(403, 'NOT_ELIGIBLE_ANSWERER', '20대 Lv.1 이상만 답할 수 있어요'),
      'GET /api/me/quiz': () => ok({ group: 'gen20', pass_mark: 4, quiz_token: 'qt-1', attempts_left: 3, questions: [1, 2, 3, 4, 5].map((i) => ({ id: i, term: `말${i}`, options: ['A', 'B', 'C', 'D'] })) }),
      'POST /api/me/quiz': () => ok({ passed: true, correct: 5, total: 5, level: 1 }),
    })
    useStore.setState({ screen: 'community-answer', questionId: 55 })
    renderApp()
    fireEvent.change(await screen.findByRole('textbox', { name: '답변 내용' }), { target: { value: '긍정 밈이에요' } })
    fireEvent.click(screen.getByRole('button', { name: '답변 보내기' }))
    expect(await screen.findByText('20대 Lv.1 이상만 답할 수 있어요')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '인증 퀴즈 풀기' }))
    for (let i = 1; i <= 5; i++) {
      await screen.findByText(`말${i}`)
      fireEvent.click(screen.getByRole('button', { name: 'A' }))
    }
    expect(await screen.findByText('인증 완료!')).toBeInTheDocument()
    expect(callsTo('GET', '/api/me/quiz')[0].url).toContain('group=gen20')
    expect(callsTo('POST', '/api/me/quiz')[0].body).toEqual({ group: 'gen20', quiz_token: 'qt-1', answers: [1, 2, 3, 4, 5].map((id) => ({ id, choice: 'A' })) })
  })

  it('퀴즈: 남은 응시 표시, 불합격 안내는 pass_mark, 다시 풀기는 새 토큰', async () => {
    let n = 0
    mockApi({
      'GET /api/me/quiz': () => ok({ group: 'org_dev', pass_mark: 3, quiz_token: `qt-${++n}`, attempts_left: 3, questions: [{ id: 1, term: '말1', options: ['A', 'B', 'C', 'D'] }] }),
      'POST /api/me/quiz': () => ok({ passed: false, correct: 0, total: 1, level: 0 }),
    })
    useStore.setState({ screen: 'quiz', quizGroup: 'org_dev' })
    renderApp()
    expect(await screen.findByText(/오늘 남은 응시 3번/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    expect(await screen.findByText('3개 이상 맞히면 인증돼요.')).toBeInTheDocument()
    expect(screen.getByText('오늘 남은 응시 2번')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '다시 풀기' }))
    await screen.findByText('말1')
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    await waitFor(() => expect(callsTo('POST', '/api/me/quiz')).toHaveLength(2))
    expect(callsTo('POST', '/api/me/quiz').map((c) => (c.body as { quiz_token: string }).quiz_token)).toEqual(['qt-1', 'qt-2'])
  })

  it('퀴즈: 이미 제출한 토큰(409) → 새 퀴즈 받기, 하루 한도(429) → 오늘은 더 풀 수 없어요', async () => {
    let n = 0
    mockApi({
      'GET /api/me/quiz': () =>
        ++n === 1
          ? ok({ group: 'org_dev', pass_mark: 3, quiz_token: 'qt-old', attempts_left: 1, questions: [{ id: 1, term: '말1', options: ['A', 'B', 'C', 'D'] }] })
          : fail(429, 'RATE_LIMITED', '인증 퀴즈는 하루 3번까지예요', { 'Retry-After': '86400' }),
      'POST /api/me/quiz': () => fail(409, 'ALREADY_SUBMITTED', '이미 채점한 퀴즈예요. 새로 받아 주세요'),
    })
    useStore.setState({ screen: 'quiz', quizGroup: 'org_dev' })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'A' }))
    expect(await screen.findByText('이미 채점한 퀴즈예요. 새로 받아 주세요')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '새 퀴즈 받기' }))
    expect(await screen.findByText('오늘은 더 풀 수 없어요')).toBeInTheDocument()
    expect(screen.getByText(/인증 퀴즈는 하루 3번까지예요 · 오늘 남은 응시 0번/)).toBeInTheDocument()
  })

  it('인증 전 답변자 배지, 채택 끝난 질문에 답하면 409 QUESTION_CLOSED 안내, 권한 없으면 신고 버튼 없음', async () => {
    let closed = false
    mockApi({
      // 대상 집단 gen50 — ME는 gen20만 인증 → 신고 불가
      'GET /api/community/questions/55': () =>
        ok({ ...QUESTION, target_group: 'gen50', is_mine: false, status: closed ? 'adopted' : 'answered', answers: [{ ...ANSWER, can_adopt: false, can_report: false, answerer: { nickname: '새싹', level: 0, certified: false, team: false } }] }),
      'POST /api/community/questions/55/answers': () => {
        closed = true
        return fail(409, 'QUESTION_CLOSED', '이미 채택이 끝난 질문이에요')
      },
    })
    useStore.setState({ screen: 'community-answer', questionId: 55 })
    renderApp()
    expect(await screen.findByText('인증 전')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '신고' })).toBeNull()
    fireEvent.change(screen.getByRole('textbox', { name: '답변 내용' }), { target: { value: '전화위복이요' } })
    fireEvent.click(screen.getByRole('button', { name: '답변 보내기' }))
    expect(await screen.findByText('이미 채택이 끝난 질문이에요.')).toBeInTheDocument() // 다시 받아 폼을 닫음
    expect(screen.queryByRole('textbox', { name: '답변 내용' })).toBeNull()
  })

  it('신고 403 FORBIDDEN은 서버 문구로 안내', async () => {
    mockApi({
      'GET /api/community/questions/55': () => ok({ ...QUESTION, status: 'answered', answers: [ANSWER] }),
      'POST /api/community/answers/81/report': () => fail(403, 'FORBIDDEN', '질문한 사람이나 그 집단 인증 회원만 신고할 수 있어요'),
    })
    useStore.setState({ screen: 'community-answer', questionId: 55 })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '신고' }))
    fireEvent.click(screen.getByRole('button', { name: '뜻이 틀려요' }))
    expect(await screen.findByText('질문한 사람이나 그 집단 인증 회원만 신고할 수 있어요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/community/answers/81/report')[0].body).toEqual({ reason: '뜻이 틀려요' })
  })

  it('질문함 탭: scope=mine|inbox|open', async () => {
    mockApi({
      'GET /api/community/questions': (c) =>
        ok(c.url.includes('scope=inbox') ? [{ id: 56, text: '‘킹받네’가 뭐예요?', target_group: 'gen20', status: 'open', answers: 0, is_mine: false, created_at: '2026-10-16T10:00:00Z' }] : []),
      'GET /api/community/questions/56': () => ok({ ...QUESTION, id: 56, text: '‘킹받네’가 뭐예요?', is_mine: false }),
    })
    useStore.setState({ screen: 'inbox' })
    renderApp()
    expect(await screen.findByText('아직 보낸 질문이 없어요.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: '받은 질문' }))
    fireEvent.click(await screen.findByText('‘킹받네’가 뭐예요?'))
    expect(await screen.findByText('받은 질문')).toBeInTheDocument()
    expect(callsTo('GET', '/api/community/questions').map((c) => c.url)).toEqual(['/api/community/questions?scope=mine', '/api/community/questions?scope=inbox'])
  })
})

describe('마이페이지·설정·검증', () => {
  it('마이페이지: 닉네임·레벨·숫자 3개·다음 레벨, 알림 탭하면 읽음 + 질문으로 (커뮤니티 스위치 켬)', async () => {
    features.community = true
    mockApi({
      'GET /api/notifications': () => ok([{ id: 4, kind: 'answer', body: '내 질문에 답변이 도착했어요', ref: { question_id: 55 }, read: false, created_at: '2026-10-16T10:05:00Z' }]),
      'POST /api/notifications/4/read': () => ok({ ok: true }),
      'GET /api/community/questions/55': () => ok(QUESTION),
    })
    useStore.setState({ screen: 'mypage' })
    renderApp()
    expect(await screen.findByText('민지')).toBeInTheDocument()
    expect(screen.getByText('20대 네이티브 Lv.2')).toBeInTheDocument()
    expect(screen.getByText('다음 레벨까지 채택 6개')).toBeInTheDocument() // LevelOut.adoptions_to_next
    expect(screen.getByText('12')).toBeInTheDocument()
    expect(screen.getByText('연속일')).toBeInTheDocument()
    fireEvent.click(await screen.findByText('내 질문에 답변이 도착했어요'))
    await waitFor(() => expect(callsTo('POST', '/api/notifications/4/read')).toHaveLength(1))
    expect(await screen.findByText('인증 회원이 확인 중…')).toBeInTheDocument()
    features.community = false
  })

  it('마이페이지(옵션 모듈 O1 켬, 커뮤니티 꺼짐): 레벨·채택·질문함 대신 우리 조직·오늘의 학습 — 기본 빌드는 tests/prepivot.test.tsx', async () => {
    mockApi({})
    useStore.setState({ screen: 'mypage' })
    renderApp()
    expect(await screen.findByText('민지')).toBeInTheDocument()
    expect(screen.getByText('신입/이직 온보딩 중 · 연속 7일')).toBeInTheDocument()
    expect(screen.queryByText('채택')).toBeNull()
    expect(screen.queryByText(/질문함/)).toBeNull()
    expect(screen.queryByText('인증 퀴즈')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /오늘의 학습/ }))
    expect(useStore.getState().screen).toBe('learn')
  })

  it('설정: 원문 저장·알림 토글은 PATCH /api/me/settings', async () => {
    mockApi({ 'PATCH /api/me/settings': (c) => ok({ ...ME, ...(c.body as object), notify: { ...ME.notify, ...((c.body as { notify?: object }).notify ?? {}) } }) })
    useStore.setState({ screen: 'settings' })
    renderApp()
    const sw = await screen.findByRole('switch', { name: '원문 저장' })
    await waitFor(() => expect(sw).toHaveAttribute('aria-checked', 'false'))
    fireEvent.click(sw)
    await waitFor(() => expect(callsTo('PATCH', '/api/me/settings')[0].body).toEqual({ save_original: true }))
    await waitFor(() => expect(sw).toHaveAttribute('aria-checked', 'true'))
    fireEvent.click(screen.getByRole('button', { name: /알림/ }))
    expect(screen.queryByRole('switch', { name: '질문 답변 도착' })).toBeNull() // 커뮤니티 스위치 꺼짐 (ADR-011)
    fireEvent.click(screen.getByRole('switch', { name: '학습 알림 (용어)' }))
    await waitFor(() => expect(callsTo('PATCH', '/api/me/settings')[1].body).toEqual({ notify: { learn: false } }))
    // 수위 높은 표현 가리기는 기기 설정 — 서버 호출 없이 바로 바뀐다
    const sw2 = screen.getByRole('switch', { name: '수위 높은 표현 가리기' })
    expect(sw2).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(sw2)
    expect(sw2).toHaveAttribute('aria-checked', 'false')
    expect(useStore.getState().hideExplicit).toBe(false)
    expect(callsTo('PATCH', '/api/me/settings')).toHaveLength(2)
    // 학습 시간: 입력 중엔 저장하지 않고 blur 때 한 번
    const time = screen.getByLabelText('학습 시간')
    fireEvent.change(time, { target: { value: '08:30' } })
    expect(callsTo('PATCH', '/api/me/settings')).toHaveLength(2)
    fireEvent.blur(time)
    await waitFor(() => expect(callsTo('PATCH', '/api/me/settings')[2].body).toEqual({ notify: { learn_time: '08:30' } }))
  })

  it('단어 검증: 후보 카드 → 쓴다(대응 표현 수정) 투표', async () => {
    const cand = { sense_id: 31, term_id: 9, term: '럭키비키', group: 'gen20', meaning: '그래도 다행', equivalents: [{ group: 'gen50', phrase: '전화위복' }], votes: { use: 1, different: 0, unknown: 0 }, my_vote: null }
    mockApi({
      'GET /api/admin/candidates': () => ok([cand]),
      'POST /api/admin/candidates/31/vote': () => ok({ ...cand, votes: { use: 2, different: 0, unknown: 0 }, my_vote: 'use' }),
    })
    useStore.setState({ screen: 'admin-verify' })
    renderApp()
    const input = await screen.findByDisplayValue('전화위복')
    fireEvent.change(input, { target: { value: '전화위복이네' } })
    fireEvent.click(screen.getByRole('button', { name: '쓴다' }))
    expect(await screen.findByText(/쓴다 2 · 뜻 다름 0 · 모름 0 · 내 투표: 쓴다/)).toBeInTheDocument()
    expect(callsTo('POST', '/api/admin/candidates/31/vote')[0].body).toEqual({ vote: 'use', equivalent: '전화위복이네' })
  })

  it('단어 검증: 인증한 집단이 없으면 안내, 투표 403은 힌트까지', async () => {
    mockApi({ 'GET /api/admin/candidates': () => ok([]) })
    useStore.setState({ screen: 'admin-verify' })
    const r = renderApp()
    expect(await screen.findByText('인증한 집단의 후보가 여기에 나와요 · 마이페이지에서 인증 퀴즈')).toBeInTheDocument()
    r.unmount()
    resetAll()
    loginAs({ screen: 'admin-verify' })
    const cand = { sense_id: 32, term_id: 9, term: '킹받네', group: 'gen20', meaning: '열받네', equivalents: [], votes: { use: 0, different: 0, unknown: 0 }, my_vote: null }
    mockApi({
      'GET /api/admin/candidates': () => ok([cand]),
      'POST /api/admin/candidates/32/vote': () => ({ status: 403, body: { data: null, error: { code: 'FORBIDDEN', message: '20대 인증 회원만 검증할 수 있어요', hint: '마이페이지에서 인증 퀴즈를 풀어 주세요' } } }),
    })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '모름' }))
    expect(await screen.findByText('20대 인증 회원만 검증할 수 있어요 · 마이페이지에서 인증 퀴즈를 풀어 주세요')).toBeInTheDocument()
  })

  it('온보딩: 로그인 상태면 시작하기에서 PUT /api/me/groups (조직 먼저, 이전 조직은 선택, 한국어는 null)', async () => {
    mockApi({ 'PUT /api/me/groups': () => ok(ME) })
    useStore.setState({ screen: 'onboarding-2', onboarded: false })
    renderApp()
    await waitFor(() => expect(useStore.getState().you.orgs).toEqual(['org_dev'])) // 서버(GET /me)의 이전 조직이 먼저 반영된다
    fireEvent.click(screen.getByRole('button', { name: '개발팀' })) // 이전 조직은 다중·비울 수 있음 → 해제
    fireEvent.click(screen.getByRole('button', { name: '시작하기' }))
    await waitFor(() => expect(callsTo('PUT', '/api/me/groups')).toHaveLength(1))
    expect(callsTo('PUT', '/api/me/groups')[0].body).toEqual({ my: { gen: 'gen20', orgs: ['org_new'] }, target: { gen: 'gen50', orgs: [], lang: null } })
    expect(useStore.getState().onboarded).toBe(true)
    expect(screen.getByRole('heading', { name: '모르는 말 찾기' })).toBeInTheDocument()
  })

  it('온보딩: 비교 세대를 해제하면 target.gen은 null', async () => {
    mockApi({ 'PUT /api/me/groups': () => ok(ME) })
    useStore.setState({ screen: 'onboarding-2', onboarded: false })
    renderApp()
    await waitFor(() => expect(useStore.getState().you.orgs).toEqual(['org_dev']))
    fireEvent.click(screen.getByRole('radio', { name: '50대+' })) // 이미 켜진 칩을 다시 누르면 해제
    fireEvent.click(screen.getByRole('button', { name: '시작하기' }))
    await waitFor(() => expect(callsTo('PUT', '/api/me/groups')).toHaveLength(1))
    expect(callsTo('PUT', '/api/me/groups')[0].body).toEqual({ my: { gen: 'gen20', orgs: ['org_new'] }, target: { gen: null, orgs: ['org_dev'], lang: null } })
  })

  it('비회원 온보딩은 스토어에만 (PUT 없음)', async () => {
    useStore.setState({ tokens: null, screen: 'onboarding-2', onboarded: false })
    mockApi({})
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '시작하기' }))
    expect(callsTo('PUT', '/api/me/groups')).toHaveLength(0)
    expect(GROUPS.length).toBeGreaterThan(0)
    vi.restoreAllMocks()
  })
})
