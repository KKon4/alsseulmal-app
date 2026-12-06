// 학습 홈·코스·세션 (ADR-012): 적응 지수·주간 점·오늘의 말(써 봤어요 미션)·출근 n일차 코스 → 퀴즈 7종(상황·빈칸·맥락) → 결과·다음 바퀴
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useStore } from '../src/store'
import { callsTo, loginAs, mockApi, ok, renderApp, resetAll } from './helpers'

const WEEK = ['월', '화', '수', '목', '금', '토', '일'].map((day, i) => ({ day, date: `2026-10-2${i}`, done: i % 2 === 0, today: i === 6 }))
const WORD = {
  term_id: 42, surface: '핫픽스', meaning: '긴급 수정 배포', nuance: '정식 배포 주기를 건너뛰는 긴급 수정', register: '바쁨',
  example: '결제 버그 핫픽스 나갑니다', situation: '장애 대응', group: 'org_dev', label: '개발팀',
  others: [{ label: '영업팀', meaning: '급한 고객 대응' }], used_today: false,
}
const HOME = {
  org: 'org_dev', org_label: '개발팀', done: 0, goal: 5, streak: 6, due: 5, total: 100, learned: 3, mastered: 12, fit: 12, days_left: 21,
  week: WEEK, word: WORD,
  courses: [
    { code: '회의·소통', title: '회의에서 살아남기', topic: '회의·소통', day: 1, total: 18, learned: 2, mastered: 5, due: 1, special: false },
    { code: '코드·리뷰', title: '코드 리뷰 통역', topic: '코드·리뷰', day: 4, total: 24, learned: 0, mastered: 0, due: 0, special: false },
    { code: '같은 말 다른 뜻', title: '같은 말, 다른 뜻', topic: '같은 말 다른 뜻', day: 9, total: 12, learned: 0, mastered: 0, due: 0, special: true },
  ],
  review_count: 2, exam_ready: false,
}
const CTX = { example: '결제 버그 핫픽스 나갑니다', situation: '장애 대응', nuance: '정식 배포 주기를 건너뛰는 긴급 수정', other_label: '영업팀', other_meaning: '급한 고객 대응', topic: '코드·리뷰' }
const SESSION = {
  mode: 'course', title: '코드 리뷰 통역', course: '코드·리뷰',
  cards: [
    {
      id: 10, kind: 'word', label: '상황 카드 · 개발팀 말', front: '결제 버그 핫픽스 나갑니다', meaning: '긴급 수정 배포', question: '개발팀 선배의 이 말, 무슨 뜻일까요?',
      options: [{ text: '긴급 수정 배포', correct: true }, { text: '배포를 되돌린다', correct: false }, { text: '코드 리뷰 승인', correct: false }],
      explanation: '‘배포를 되돌린다’는 ‘롤백’의 뜻', seed: true, quiz: 'scene', term_id: 42, context: CTX,
    },
    {
      id: 11, kind: 'word', label: '빈칸 카드 · 개발팀 말', front: '결제 버그 ____ 나갑니다', meaning: '긴급 수정 배포', question: '빈칸에 들어갈 개발팀 말은?',
      options: [{ text: '핫픽스', correct: true }, { text: '롤백', correct: false }, { text: 'LGTM', correct: false }],
      explanation: '‘롤백’은 배포를 이전 버전으로 되돌린다', seed: true, quiz: 'cloze', term_id: 42, context: { ...CTX, nuance: '', other_meaning: '', other_label: '' },
    },
  ],
}
const REVIEW_OK = { next_due: '2026-11-02T00:00:00Z', score_delta: 10, done: 1, streak: 7 }

beforeEach(() => {
  resetAll({ screen: 'learn' })
  loginAs()
})

describe('학습 홈', () => {
  it('적응 지수·졸업 예상·주간 점·오늘의 카드·오늘의 말·Day 코스·복습함·잠긴 졸업 시험', async () => {
    mockApi({ 'GET /api/learn/home': () => ok(HOME) })
    renderApp()
    expect(await screen.findByText('개발팀 말 적응 지수')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '적응 지수 12%' })).toBeInTheDocument()
    expect(screen.getByText('익힌 말 12/100 · 학습 중 3')).toBeInTheDocument()
    expect(screen.getByText('이 속도면 21일 뒤 졸업')).toBeInTheDocument()
    const dots = document.querySelectorAll('#weekDots > div')
    expect(dots).toHaveLength(7)
    expect(document.querySelectorAll('#weekDots .done')).toHaveLength(4)
    expect(dots[6].className).toContain('today')
    expect(screen.getByText('오늘의 카드 풀기 · 5장')).toBeInTheDocument()
    // 오늘의 말
    const word = document.querySelector('#wordOfDay')!
    expect(within(word as HTMLElement).getByText('핫픽스')).toBeInTheDocument()
    expect(within(word as HTMLElement).getByText(/결제 버그 핫픽스 나갑니다/)).toBeInTheDocument()
    expect(within(word as HTMLElement).getByText(/영업팀에서는 ‘급한 고객 대응’/)).toBeInTheDocument()
    // 코스: Day n · 제목 · 진도, 특별 코스
    expect(screen.getByText('개발팀 온보딩 코스 · 출근 1일차부터')).toBeInTheDocument()
    const courses = document.querySelectorAll('#courses .course')
    expect(courses).toHaveLength(3)
    expect(courses[0].textContent).toContain('Day 1회의에서 살아남기')
    expect(courses[0].textContent).toContain('5/18 익힘 · 학습 중 2')
    expect(courses[0].textContent).toContain('복습 1')
    expect(courses[2].className).toContain('special')
    expect(courses[2].textContent).toContain('특별같은 말, 다른 뜻')
    // 복습함·졸업 시험
    expect(screen.getByText('2장 ›')).toBeInTheDocument()
    expect(screen.getByText('적응 지수 30%부터 열려요')).toBeInTheDocument()
    expect(document.querySelector('#btnExam')).toBeDisabled()
    expect(document.querySelector('#btnReview')).not.toBeDisabled()
  })

  it("'오늘 이 말 써 봤어요' 미션 → POST /learn/used → 체크 상태·진도 갱신", async () => {
    mockApi({
      'GET /api/learn/home': () => ok(HOME),
      'POST /api/learn/used': () => ok({ done: 1, streak: 7, already: false }),
    })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '오늘 이 말 써 봤어요' }))
    expect(await screen.findByRole('button', { name: '오늘 써 봤어요 ✓' })).toBeDisabled()
    expect(callsTo('POST', '/api/learn/used')[0].body).toEqual({ term_id: 42 })
    expect(screen.getByText('1/5 완료 · 연속 7일')).toBeInTheDocument()
  })

  it('복습함이 비면 비활성, 졸업 시험은 열리면 활성', async () => {
    mockApi({ 'GET /api/learn/home': () => ok({ ...HOME, review_count: 0, exam_ready: true }) })
    renderApp()
    expect(await screen.findByText('아직 없어요')).toBeInTheDocument()
    expect(document.querySelector('#btnReview')).toBeDisabled()
    expect(screen.getByText('10문 · 8개 이상 합격 ›')).toBeInTheDocument()
    expect(document.querySelector('#btnExam')).not.toBeDisabled()
  })
})

describe('코스 세션', () => {
  it('코스 시작 → 상황 카드(말풍선·상황) → 정답 뒤 맥락(어감·다른 데서는) → 빈칸 카드(뜻 힌트) → 결과 → 다음 바퀴', async () => {
    mockApi({
      'GET /api/learn/home': () => ok(HOME),
      'POST /api/learn/session': () => ok(SESSION),
      'POST /api/cards/10/review': () => ok(REVIEW_OK),
      'POST /api/cards/11/review': () => ok({ ...REVIEW_OK, score_delta: 0, done: 1 }),
    })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '코드 리뷰 통역 시작' }))
    expect(await screen.findByRole('heading', { name: '코드 리뷰 통역' })).toBeInTheDocument()
    expect(callsTo('POST', '/api/learn/session')[0].body).toEqual({ mode: 'course', course: '코드·리뷰', size: 8 })
    expect(screen.getByText('1/2', { selector: '#sessionProg' })).toBeInTheDocument()
    // 상황 카드: 상황 태그 + 말풍선, 뜻 힌트 없음
    expect(screen.getByText('장애 대응')).toBeInTheDocument()
    expect(screen.getByText('“결제 버그 핫픽스 나갑니다”', { selector: '#flashWord' })).toBeInTheDocument()
    expect(document.querySelector('#flashMean')).toBeNull()
    expect(document.querySelector('#flashContext')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '긴급 수정 배포' }))
    expect(screen.getByText('정답! +10점')).toBeInTheDocument()
    const ctx = await screen.findByRole('note')
    expect(ctx.textContent).toContain('어감 정식 배포 주기를 건너뛰는 긴급 수정')
    expect(ctx.textContent).toContain('다른 데서는 영업팀: 급한 고객 대응')
    expect(ctx.textContent).not.toContain('이렇게 써요') // 상황 카드는 예문이 곧 앞면
    expect(callsTo('POST', '/api/cards/10/review')[0].body).toEqual({ correct: true })
    fireEvent.click(screen.getByRole('button', { name: '다음 카드' }))
    // 빈칸 카드: ____ 강조 + 뜻 힌트
    expect(screen.getByText('2/2', { selector: '#sessionProg' })).toBeInTheDocument()
    expect(document.querySelector('#flashWord mark')?.textContent).toBe('____')
    expect(screen.getByText('뜻: 긴급 수정 배포')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '롤백' }))
    expect(screen.getByText('이 뜻은 아니에요 → ‘롤백’은 배포를 이전 버전으로 되돌린다')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '핫픽스' }))
    fireEvent.click(screen.getByRole('button', { name: '결과 보기' }))
    expect(screen.getByText('코드 리뷰 통역 한 바퀴 끝!')).toBeInTheDocument()
    expect(document.querySelector('#sessionDone')?.textContent).toContain('한 번에 맞힌 카드 1/2')
    fireEvent.click(screen.getByRole('button', { name: '다음 바퀴' }))
    await waitFor(() => expect(callsTo('POST', '/api/learn/session')).toHaveLength(2))
    expect(callsTo('POST', '/api/learn/session')[1].body).toEqual({ mode: 'course', course: '코드·리뷰', size: 8 })
  })

  it('졸업 시험: 8개 미만이면 불합격 안내, 홈으로 돌아가면 홈을 다시 읽는다', async () => {
    mockApi({
      'GET /api/learn/home': () => ok({ ...HOME, exam_ready: true }),
      'POST /api/learn/session': () => ok({ ...SESSION, mode: 'exam', title: '졸업 시험', course: null, cards: SESSION.cards.slice(0, 1) }),
      'POST /api/cards/10/review': () => ok(REVIEW_OK),
    })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: /졸업 시험/ }))
    expect(await screen.findByRole('heading', { name: '졸업 시험' })).toBeInTheDocument()
    expect(callsTo('POST', '/api/learn/session')[0].body).toEqual({ mode: 'exam', size: 8 })
    expect(screen.getByText('8개 이상 합격')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '긴급 수정 배포' }))
    fireEvent.click(await screen.findByRole('button', { name: '결과 보기' }))
    expect(screen.getByText('아쉽게 불합격')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '학습 홈으로' }))
    expect(await screen.findByText('개발팀 말 적응 지수')).toBeInTheDocument()
    expect(callsTo('GET', '/api/learn/home').length).toBeGreaterThanOrEqual(2)
  })

  it('비회원은 로그인 안내', async () => {
    mockApi({})
    useStore.setState({ tokens: null })
    renderApp()
    expect(await screen.findByText('로그인하면 카드 저장·퀴즈 복습을 쓸 수 있어요')).toBeInTheDocument()
    expect(callsTo('GET', '/api/learn/home')).toHaveLength(0)
  })
})
