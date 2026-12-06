// 기기 통합 — 역공학 과제(Todoist 데스크톱, ADR-014)에서 만든 구조를 핵심 제품 R3·R1로 옮긴 것 (ADR-015)
//  배지 = 처리할 기한 수 · 빠른 입력(서류 넣기 전역 진입) · 기기 알림(지금 확인/30분 뒤/내일 09:00, 스누즈는 서버) · 복귀 재동기화 · 딥링크
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { applyBadge } from '../src/lib/badge'
import { consumeUrlIntents, handleAlertAction } from '../src/lib/desktop'
import { deadlineActions, deadlineTag, learnNotificationText, snoozeUntil } from '../src/lib/osNotify'
import { features } from '../src/lib/features'
import { useStore } from '../src/store'
import { DOC, HOME_A, SAMPLES } from './docFixtures'
import { callsTo, loginAs, ME, mockApi, ok, renderApp, resetAll } from './helpers'

const last = <T,>(xs: T[]): T | undefined => xs[xs.length - 1]

const WORD = { term_id: 42, surface: '컨펌', meaning: '결정권자의 확인·승인', nuance: '', register: '중립', example: '', situation: '', group: 'org_dev', label: '개발팀', others: [], used_today: false }
const HOME = {
  org: 'org_dev', org_label: '개발팀', done: 0, goal: 5, streak: 1, due: 3, total: 115, learned: 0, mastered: 0, fit: 0, days_left: null,
  week: ['월', '화', '수', '목', '금', '토', '일'].map((day, i) => ({ day, date: `2026-11-1${i}`, done: false, today: i === 6 })),
  word: WORD, courses: [], review_count: 0, exam_ready: false,
}
const base = { 'GET /api/deadlines': () => ok(HOME_A), 'GET /api/learn/home': () => ok(HOME), 'GET /api/docs/samples': () => ok(SAMPLES) }

class FakeNotification {
  static permission: NotificationPermission = 'granted'
  static requestPermission = vi.fn(async () => FakeNotification.permission)
  static created: { title: string; opts?: NotificationOptions }[] = []
  onclick: (() => void) | null = null
  constructor(title: string, opts?: NotificationOptions) {
    FakeNotification.created.push({ title, opts })
  }
  close() {}
}

beforeEach(() => {
  resetAll({ screen: 'docs' })
  FakeNotification.created = []
  FakeNotification.permission = 'granted'
  FakeNotification.requestPermission.mockClear()
  vi.stubGlobal('Notification', FakeNotification)
  document.title = '알쓸말'
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('배지 = 처리할 기한 수 (숫자 하나의 의미)', () => {
  it('applyBadge: 탭 제목 (n) 알쓸말, 0이면 원래대로, 999 넘으면 999+', () => {
    applyBadge(3)
    expect(document.title).toBe('(3) 알쓸말')
    applyBadge(1200)
    expect(document.title).toBe('(999+) 알쓸말')
    applyBadge(0)
    expect(document.title).toBe('알쓸말')
  })
  it("로그인하면 '기한' 탭과 탭 제목에 처리할 기한 수 — 학습 카드 수(옵션 모듈)는 배지에 섞지 않는다", async () => {
    mockApi(base)
    loginAs()
    renderApp()
    await waitFor(() => expect(screen.getByLabelText('처리할 기한 2건')).toHaveTextContent('2'))
    await waitFor(() => expect(document.title).toBe('(2) 알쓸말'))
    expect(document.querySelector('#tabbar [data-tab="deadlines"] .tabcount')).not.toBeNull()
    expect(document.querySelectorAll('#tabbar .tabcount')).toHaveLength(1) // 용어 탭에는 숫자가 없다
    // 학습 카드 수(ADR-014의 학습 탭 배지)는 용어 모듈 안의 '학습' 하위 탭으로 옮겼다
    useStore.getState().go('lookup')
    await waitFor(() => expect(screen.getByLabelText('오늘 남은 카드 3장')).toHaveTextContent('3'))
    expect(screen.getByLabelText('오늘 남은 카드 3장').closest('[role="tab"]')).toHaveTextContent('학습')
    expect(document.title).toBe('(2) 알쓸말') // 탭 제목은 여전히 기한 수
    expect([...document.querySelectorAll('#tabbar .tab span:first-of-type')].map((e) => e.textContent)).toEqual(['문서', '기한', '용어', '설정'])
  })
  it('조직 말 학습(옵션 모듈)을 꺼도 탭은 문서 · 기한 · 용어 · 설정 — 용어 탭은 서류 용어다 (ADR-016)', () => {
    mockApi(base)
    useStore.setState({ o1: false })
    renderApp()
    expect([...document.querySelectorAll('#tabbar .tab')].map((e) => e.getAttribute('data-tab'))).toEqual(['docs', 'deadlines', 'terms', 'settings'])
  })
  it('하루 한 번 방문을 센다 (배지 수와 함께 — 7일 재방문 지표)', async () => {
    mockApi(base)
    loginAs()
    renderApp()
    await waitFor(() => expect(callsTo('POST', '/api/events').map((c) => c.body)).toContainEqual({ name: 'visit', props: { badge: 2, segment: 'A', o1: true } }))
    expect(localStorage.getItem('alss-visit-day')).toBe(JSON.stringify(new Date().toISOString().slice(0, 10)))
  })
})

describe('빠른 입력 (Ctrl/⌘+K · "/") — "서류 넣기" 전역 진입', () => {
  it('긴 글 → 서류 넣기로 가서 바로 점검, 짧은 말 → 용어 찾기', async () => {
    mockApi({ ...base, 'POST /api/docs/analyze': () => ok(DOC) })
    loginAs()
    renderApp()
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const input = await screen.findByLabelText('빠른 입력')
    // 짧은 말 = 용어 찾기 — 용어 탭(서류 용어)에서 찾는다 (ADR-016)
    fireEvent.change(input, { target: { value: '근저당' } })
    expect(screen.getByRole('button', { name: '“근저당” 용어 찾기' })).toBeInTheDocument()
    fireEvent.submit(input.closest('form')!)
    await waitFor(() => expect(useStore.getState().screen).toBe('terms'))
    expect(useStore.getState().termQuery).toBe('근저당')
    expect(callsTo('GET', '/api/lookup')).toHaveLength(0) // 조직 말 찾기는 부르지 않는다
    expect(screen.queryByLabelText('빠른 입력')).toBeNull()
    // 긴 글 = 서류 내용 → 서류 넣기 → 바로 점검
    const long = '임차인은 2026. 11. 28.까지 전입신고를 마친다. 보증금은 새로운 임차인이 구해진 후에 반환하기로 한다.'
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    const again = await screen.findByLabelText('빠른 입력')
    fireEvent.change(again, { target: { value: long } })
    expect(screen.getByRole('button', { name: '이 내용으로 서류 점검' })).toBeInTheDocument()
    fireEvent.submit(again.closest('form')!)
    await waitFor(() => expect(callsTo('POST', '/api/docs/analyze')[0]?.body).toMatchObject({ text: long, source: 'paste', llm: false }))
    await waitFor(() => expect(useStore.getState().screen).toBe('doc'))
    expect(callsTo('POST', '/api/events').map((c) => c.body)).toContainEqual({ name: 'doc_add_open', props: { from: 'palette' } })
  })
  it('"/" 로도 열리고 입력 중에는 가로채지 않으며 Esc 로 닫힌다 · 여러 줄 붙여넣기는 곧바로 서류 넣기', async () => {
    mockApi({ ...base, 'POST /api/docs/analyze': () => ok(DOC) })
    loginAs()
    renderApp()
    fireEvent.keyDown(window, { key: '/' })
    const input = await screen.findByLabelText('빠른 입력')
    fireEvent.keyDown(input, { key: '/' }) // 입력 중 — 두 번째 팔레트가 뜨지 않는다
    expect(screen.getAllByLabelText('빠른 입력')).toHaveLength(1)
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByLabelText('빠른 입력')).toBeNull())
    fireEvent.keyDown(window, { key: '/' })
    const pasted = '납부기한: 2026. 12. 5.\n납부할 세액 금 10,000원'
    fireEvent.paste(await screen.findByLabelText('빠른 입력'), { clipboardData: { getData: () => pasted } })
    await waitFor(() => expect(callsTo('POST', '/api/docs/analyze')[0]?.body).toMatchObject({ text: pasted }))
  })
  it('빈 채로 Enter 면 서류 넣기 화면', async () => {
    mockApi({ ...base, 'POST /api/docs/analyze': () => ok(DOC) })
    useStore.setState({ o1: false })
    renderApp()
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    const input = await screen.findByLabelText('빠른 입력')
    expect(screen.queryByRole('button', { name: /용어 찾기/ })).toBeNull()
    fireEvent.submit(input.closest('form')!)
    expect(useStore.getState().screen).toBe('doc-new')
    expect(useStore.getState().docDraft).toMatchObject({ text: '', auto: false })
  })
})

describe('기기 알림 — 기한 (지금 확인 · 30분 뒤 · 내일 09:00)', () => {
  it('액션 이름·태그·스누즈 시각 (학습 알림 문구는 옵션 모듈에서 그대로)', () => {
    expect(deadlineActions('08:30')).toEqual([
      { action: 'open', title: '지금 확인' },
      { action: 'snooze30', title: '30분 뒤' },
      { action: 'tomorrow', title: '내일 08:30' },
    ])
    expect(deadlineTag(11)).toBe('alss-deadline-11')
    expect(learnNotificationText({ due: 3, word: '컨펌', meaning: '결정권자의 확인·승인' })).toEqual({ title: '오늘 복습할 카드 3장', body: '오늘의 말 “컨펌” — 결정권자의 확인·승인' })
    const now = new Date('2026-11-15T10:00:00+09:00')
    expect(new Date(snoozeUntil('snooze30', '09:00', now)!).getTime() - now.getTime()).toBe(30 * 60_000)
    const t = new Date(snoozeUntil('tomorrow', '08:30', now)!)
    expect([t.getHours(), t.getMinutes(), t.getDate()]).toEqual([8, 30, 16])
    expect(snoozeUntil('open')).toBeNull()
    expect(snoozeUntil('start')).toBeNull()
  })

  it('설정 › 알림: 기기 알림 켜기 → 권한 요청 → PATCH notify.os, 미리보기 = 다음 기한 1건, 30분 뒤 → 그 기한의 스누즈를 서버에', async () => {
    let me = { ...ME, notify: { ...ME.notify, os: false } }
    mockApi({
      ...base,
      'GET /api/me': () => ok(me),
      'PATCH /api/me/settings': (c) => {
        const body = c.body as { notify?: Record<string, unknown> }
        me = { ...me, notify: { ...me.notify, ...(body.notify ?? {}) } as typeof me.notify }
        return ok(me)
      },
      'PATCH /api/deadlines/11': (c) => ok({ ...HOME_A.next[0], ...(c.body as object) }),
    })
    loginAs()
    renderApp()
    useStore.getState().go('settings')
    fireEvent.click(await screen.findByRole('button', { name: /^알림/ }))
    expect(screen.getByRole('switch', { name: '기한 알림 (D-7 · D-3 · D-1 · 당일)' })).toHaveAttribute('aria-checked', 'true')
    const sw = await screen.findByRole('switch', { name: '기기 알림 (OS)' })
    expect(sw).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(sw)
    await waitFor(() => expect(last(callsTo('PATCH', '/api/me/settings'))?.body).toEqual({ notify: { os: true } }))
    expect(FakeNotification.requestPermission).toHaveBeenCalled()
    await waitFor(() => expect(screen.getByRole('switch', { name: '기기 알림 (OS)' })).toHaveAttribute('aria-checked', 'true'))
    // 미리보기: 기기 알림 1건 + 같은 내용의 카드 (다음 기한 1건, 날짜의 출처가 본문에)
    fireEvent.click(screen.getAllByRole('button', { name: '미리보기' })[0])
    const card = await screen.findByRole('status', { name: '기기 알림 미리보기' })
    expect(card).toHaveTextContent('전입신고 D-3 · 11/28까지')
    expect(card).toHaveTextContent('주민센터 또는 정부24 · 특약 ③ 기준')
    await waitFor(() => expect(last(FakeNotification.created)?.title).toBe('전입신고 D-3 · 11/28까지'))
    expect(last(FakeNotification.created)?.opts).toMatchObject({ tag: 'alss-deadline-11', body: '주민센터 또는 정부24 · 특약 ③ 기준', data: { kind: 'deadline', id: 11 } })
    // 30분 뒤 → 서버에 그 기한의 스누즈 저장 (상태의 주인은 서버)
    fireEvent.click(screen.getByRole('button', { name: '30분 뒤' }))
    await waitFor(() => {
      const b = last(callsTo('PATCH', '/api/deadlines/11'))?.body as { snooze_until?: string }
      expect(new Date(b!.snooze_until!).getTime()).toBeGreaterThan(Date.now() + 29 * 60_000)
    })
    expect(callsTo('POST', '/api/events').map((c) => c.body)).toContainEqual({ name: 'alert_action', props: { action: 'snooze30', kind: 'deadline', source: 'preview' } })
    // 알림 시각: 입력 중엔 저장하지 않고 blur 때 한 번
    const time = screen.getByLabelText('알림 시각')
    fireEvent.change(time, { target: { value: '08:30' } })
    fireEvent.blur(time)
    await waitFor(() => expect(last(callsTo('PATCH', '/api/me/settings'))?.body).toEqual({ notify: { deadline_time: '08:30' } }))
    fireEvent.click(screen.getByRole('switch', { name: '시즌 알림 (일·사업 · 신고·납부 시즌)' }))
    await waitFor(() => expect(last(callsTo('PATCH', '/api/me/settings'))?.body).toEqual({ notify: { season: false } }))
  })

  it('권한이 막혀 있으면 상태만 보여 주고 오류 없이 앱 내 알림으로 남는다 (실패해도 계속)', async () => {
    FakeNotification.permission = 'denied'
    mockApi(base)
    loginAs()
    renderApp()
    useStore.getState().go('settings')
    fireEvent.click(await screen.findByRole('button', { name: /^알림/ }))
    expect(await screen.findByText('브라우저에서 차단됨')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('switch', { name: '기기 알림 (OS)' }))
    expect(await screen.findByText('브라우저 설정에서 알림을 허용해 주세요')).toBeInTheDocument()
    expect(callsTo('PATCH', '/api/me/settings')).toHaveLength(0)
  })

  it('새 기한 알림이 오면(기기 알림 켬·권한 있음) OS 알림을 한 번만, 학습·시즌 알림도 같은 길로', async () => {
    const me = { ...ME, notify: { ...ME.notify, os: true, deadline_time: '08:30' } }
    const at = new Date().toISOString()
    const notis = [
      { id: 103, kind: 'season', body: '11월 신고 시즌: 종합소득세 중간예납 D-5 · 11/30까지', ref: { slot: 'x', season: 'income_tax_mid-2026-11', detail: '홈택스 · 일반 일정 — 확인 필요' }, read: false, created_at: at },
      { id: 102, kind: 'deadline', body: '전입신고 D-3 · 11/28까지', ref: { slot: '11:2026-11-28:3', deadline_id: 11, detail: '주민센터 또는 정부24 · 특약 ③ 기준' }, read: false, created_at: at },
      { id: 101, kind: 'learn', body: '오늘의 학습 카드 3장이 기다리고 있어요', ref: { slot: '2026-11-25', due: 3 }, read: false, created_at: at },
      { id: 100, kind: 'deadline', body: '읽은 알림', ref: { deadline_id: 12 }, read: true, created_at: at },
      { id: 99, kind: 'answer', body: '답변 도착', ref: {}, read: false, created_at: at },
    ]
    mockApi({ ...base, 'GET /api/me': () => ok(me), 'GET /api/notifications': () => ok(notis) })
    loginAs()
    renderApp()
    await waitFor(() => expect(FakeNotification.created).toHaveLength(3))
    const byTitle = Object.fromEntries(FakeNotification.created.map((n) => [n.title, n.opts]))
    expect(byTitle['전입신고 D-3 · 11/28까지']).toMatchObject({ tag: 'alss-deadline-11', body: '주민센터 또는 정부24 · 특약 ③ 기준', data: { kind: 'deadline', id: 11 } })
    expect(byTitle['11월 신고 시즌: 종합소득세 중간예납 D-5 · 11/30까지']).toMatchObject({ data: { kind: 'season' } })
    expect(byTitle['오늘 복습할 카드 3장']).toMatchObject({ tag: 'alss-learn' })
    expect(localStorage.getItem('alss-noti-seen')).toBe('103')
    expect(callsTo('POST', '/api/events').filter((c) => (c.body as { name: string }).name === 'alert_shown')).toHaveLength(3)
  })

  it('기본 빌드(조직 말 학습 닫힘): 학습 알림은 기기 알림으로 띄우지 않는다 — 기한·시즌만', async () => {
    features.o1 = false
    try {
      const me = { ...ME, notify: { ...ME.notify, os: true } }
      const at = new Date().toISOString()
      const notis = [
        { id: 203, kind: 'season', body: '11월 신고 시즌: 종합소득세 중간예납 D-5 · 11/30까지', ref: { detail: '홈택스' }, read: false, created_at: at },
        { id: 202, kind: 'deadline', body: '전입신고 D-3 · 11/28까지', ref: { deadline_id: 11, detail: '주민센터 또는 정부24' }, read: false, created_at: at },
        { id: 201, kind: 'learn', body: '오늘의 학습 카드 3장이 기다리고 있어요', ref: { slot: '2026-11-25', due: 3 }, read: false, created_at: at },
      ]
      mockApi({ ...base, 'GET /api/me': () => ok(me), 'GET /api/notifications': () => ok(notis) })
      loginAs()
      renderApp()
      await waitFor(() => expect(FakeNotification.created).toHaveLength(2))
      await new Promise((r) => setTimeout(r, 30))
      expect(FakeNotification.created.map((n) => n.title).sort()).toEqual(['11월 신고 시즌: 종합소득세 중간예납 D-5 · 11/30까지', '전입신고 D-3 · 11/28까지'])
      expect(FakeNotification.created.some((n) => /학습|복습|카드/.test(n.title + (n.opts?.body ?? '')))).toBe(false)
      expect(callsTo('GET', '/api/learn/home')).toHaveLength(0) // 학습 홈도 부르지 않는다
      // 알림의 '지금 풀기'(옛 학습 알림) · 바로가기 ?go=learn 으로 들어와도 용어 탭(서류 용어)으로 온다
      consumeUrlIntents('?action=start')
      expect(useStore.getState().screen).toBe('terms')
      useStore.getState().go('docs')
      consumeUrlIntents('?go=learn')
      expect(useStore.getState().screen).toBe('terms')
    } finally {
      features.o1 = true
    }
  })

  it("알림의 '지금 확인' → 기한 탭의 그 카드 (서비스 워커 메시지 · ?action= 딥링크 · 바로가기 ?go=)", async () => {
    mockApi(base)
    loginAs()
    renderApp()
    await handleAlertAction('open', { kind: 'deadline', id: 12 })
    expect(useStore.getState()).toMatchObject({ screen: 'deadlines', focusDeadline: 12 })
    useStore.getState().go('docs')
    consumeUrlIntents('?action=open&kind=deadline&id=11')
    expect(useStore.getState()).toMatchObject({ screen: 'deadlines', focusDeadline: 11 })
    consumeUrlIntents('?go=doc-new')
    expect(useStore.getState().screen).toBe('doc-new')
    consumeUrlIntents('?go=terms') // 앱 바로가기 '모르는 말 찾기' (vite.config.ts 의 manifest.shortcuts)
    expect(useStore.getState().screen).toBe('terms')
    consumeUrlIntents('?go=lookup')
    expect(useStore.getState().screen).toBe('lookup')
    consumeUrlIntents('?go=admin-verify') // 허용 목록 밖은 무시
    expect(useStore.getState().screen).toBe('lookup')
    consumeUrlIntents('?action=start') // 학습 알림(옵션 모듈)의 '지금 풀기'
    expect(useStore.getState().screen).toBe('learn')
  })
})

describe('포커스 복귀 재동기화 (Todoist: powerMonitor resume → sendRequestSync)', () => {
  it('visibilitychange(visible) 에 기한·알림을 다시 읽는다 — D-day 를 다시 센다', async () => {
    mockApi(base)
    loginAs()
    renderApp()
    await waitFor(() => expect(callsTo('GET', '/api/deadlines').length).toBeGreaterThanOrEqual(1))
    const before = { d: callsTo('GET', '/api/deadlines').length, n: callsTo('GET', '/api/notifications').length }
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    await waitFor(() => expect(callsTo('GET', '/api/deadlines').length).toBeGreaterThan(before.d))
    await waitFor(() => expect(callsTo('GET', '/api/notifications').length).toBeGreaterThan(before.n))
  })
})
