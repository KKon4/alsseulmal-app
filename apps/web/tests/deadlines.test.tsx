// 기한 탭 (R3, 보고서 그림 6): 띠·다음 3건·출처 태그·원문 발췌, 완료·스누즈·확인·기준일 재계산, 시즌(사업주 B), 알림 미리보기
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { DeadlineHome } from '../src/api/client'
import { useStore } from '../src/store'
import { FIXED_DATE, GUARANTEE, HOME_A, HOME_B, MOVE_IN } from './docFixtures'
import { callsTo, loginAs, ME, mockApi, ok, renderApp, resetAll } from './helpers'

const last = <T,>(xs: T[]): T | undefined => xs[xs.length - 1]
const card = (id: number) => document.querySelector(`[data-deadline="${id}"]`) as HTMLElement
const tags = (id: number) => [...card(id).querySelectorAll('.dtag')].map((t) => t.textContent)
const patches = (id: number) => callsTo('PATCH', `/api/deadlines/${id}`).map((c) => c.body as Record<string, unknown>)

function mockHome(home: () => DeadlineHome, extra: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    'GET /api/deadlines': () => ok(home()),
    'PATCH /api/deadlines/11': (c) => ok({ ...MOVE_IN, ...(c.body as object) }),
    'PATCH /api/deadlines/12': (c) => ok({ ...FIXED_DATE, ...(c.body as object) }),
    ...extra,
  })
}

beforeEach(() => {
  resetAll({ screen: 'deadlines' })
  loginAs()
})

describe('임차인 A — 기한 카드', () => {
  it('띠·탭 배지·다음 기한 3건, 카드마다 날짜의 출처(발췌·근거·확신도 / 확인 필요 / 전문가 확인 필요)', async () => {
    mockHome(() => HOME_A)
    renderApp()
    expect(await screen.findByRole('heading', { name: '기한 카드' })).toBeInTheDocument()
    expect(screen.getByText('임대차계약서 (가상 예시) · 다음 기한 3건')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: '집 계약' })).toHaveAttribute('aria-checked', 'true') // 사람이 아니라 서류의 묶음으로 부른다
    const band = document.querySelector('#deadlineBand')!
    expect(band).toHaveTextContent('2이번 주 처리할 기한 2건놓치면 되돌리기 어려워요 · 알림 09:00')
    expect(screen.getByLabelText('처리할 기한 2건')).toHaveTextContent('2') // '기한' 탭의 숫자 = 띠의 숫자
    await waitFor(() => expect(document.title).toBe('(2) 알쓸말')) // 배지 = 처리할 기한 수
    expect(document.querySelector('.appbar [data-go="doc-new"]')).toHaveTextContent('서류 넣기') // 전역 버튼
    // 다음 기한 3건만 위에 (나머지·완료는 접혀 있다)
    expect([...document.querySelectorAll('#deadlineNext .dl-title')].map((e) => e.textContent)).toEqual(['전입신고', '확정일자 받기', '전세보증보험 가입 검토'])
    expect(screen.queryByText('주택 임대차 계약 신고')).toBeNull()
    expect(screen.queryByText('잔금 지급')).toBeNull()
    // 원문에 적힌 날짜: 발췌 + 날짜 강조 + 근거 + 확신도 + 알림
    expect(card(11).querySelector('.quote-box')).toHaveTextContent('[가상 예시 원문] ③ 임차인은 2026. 11. 28.까지 전입신고를 마친다.')
    expect(card(11).querySelector('.quote-box mark.hl-date')).toHaveTextContent('2026. 11. 28.')
    expect(card(11).querySelector('.dl-meta')).toHaveTextContent('11/28(토)까지 · 주민센터 또는 정부24')
    expect(tags(11)).toEqual(['근거 특약 ③ (가상)', '확신도 높음', '알림 09:00'])
    // 원문에 없는 날짜: 발췌 없이 "확인 필요"
    expect(card(12).querySelector('.quote-box')).toBeNull()
    expect(tags(12)).toEqual(['확인 필요', '알림 09:00'])
    // 확신 낮음: "전문가 확인 필요"
    expect(tags(13)).toEqual(['전문가 확인 필요', '확신도 낮음', '알림 09:00'])
    // 더 보기 · 완료 펼치기
    fireEvent.click(screen.getByRole('button', { name: /기한 더 보기 1건/ }))
    expect(screen.getByText('주택 임대차 계약 신고')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /완료 1건/ }))
    expect(within(card(15)).getByText('완료')).toBeInTheDocument()
    // 꼭 있어야 하는 고지는 줄여도 남긴다: 계산한 날짜 = 확인 필요 · 공휴일 미반영 · 검수 전
    expect(screen.getByText(/계산한 날짜는 “확인 필요”.*공휴일은 반영하지 못하고, 규칙과 근거는 전문가 검수 전이에요/)).toBeInTheDocument()
  })

  it('체크하면 완료(PATCH done) → 목록을 다시 읽는다', async () => {
    let home = HOME_A
    mockHome(() => home)
    renderApp()
    const box = await screen.findByRole('checkbox', { name: '전입신고 완료' })
    // 완료한 뒤 서버가 돌려줄 상태
    home = { ...HOME_A, count: 1, band: { ...HOME_A.band, n: 1, title: '이번 주 처리할 기한 1건' }, next: [FIXED_DATE, GUARANTEE], done: [{ ...MOVE_IN, done: true }] }
    fireEvent.click(box)
    await waitFor(() => expect(patches(11)).toEqual([{ done: true }]))
    await waitFor(() => expect(callsTo('GET', '/api/deadlines').length).toBeGreaterThanOrEqual(2))
    await waitFor(() => expect(screen.getByLabelText('처리할 기한 1건')).toBeInTheDocument())
    expect(await screen.findByText('완료했어요 · 잘하셨어요')).toBeInTheDocument()
  })

  it('카드를 펼치면: 설명·근거, 원문과 대조했어요(verified), 스누즈(서버 저장), 기준일 재계산, 날짜 고치기', async () => {
    mockHome(() => HOME_A)
    renderApp()
    await screen.findByRole('heading', { name: '기한 카드' })
    // 원문 날짜 카드: 확인 + 스누즈
    fireEvent.click(within(card(11)).getByRole('button', { name: /전입신고/, expanded: false }))
    expect(within(card(11)).getByText('확정일자와 같은 날 받으세요.')).toBeInTheDocument()
    expect(within(card(11)).queryByLabelText('전입신고 기준일')).toBeNull() // 원문에 적힌 날짜는 기준일로 다시 계산하지 않는다
    fireEvent.click(within(card(11)).getByRole('button', { name: '원문과 대조했어요' }))
    await waitFor(() => expect(patches(11)).toEqual([{ verified: true }]))
    fireEvent.click(within(card(11)).getByRole('button', { name: '30분 뒤 알림' }))
    await waitFor(() => expect(patches(11)).toHaveLength(2))
    const until = new Date(String(patches(11)[1].snooze_until)).getTime()
    expect(until).toBeGreaterThan(Date.now() + 29 * 60_000)
    expect(until).toBeLessThan(Date.now() + 31 * 60_000)
    // 계산한 날짜 카드: 근거에 '일반 규칙 · 검수 전' + 기준일을 바꾸면 다시 계산
    fireEvent.click(within(card(12)).getByRole('button', { name: /확정일자 받기/, expanded: false }))
    expect(within(card(12)).getByText('주택임대차보호법 제3조의2(확정일자와 우선변제) — 일반 규칙 · 검수 전')).toBeInTheDocument()
    expect(within(card(12)).getByText('원문에 적힌 날짜가 아니에요. 원문·기관에서 꼭 확인하세요.')).toBeInTheDocument()
    expect(within(card(12)).getByText(/기준일 \(입주\(전입\)일 11\/24\)이 바뀌었나요/)).toBeInTheDocument()
    fireEvent.change(within(card(12)).getByLabelText('확정일자 받기 기준일'), { target: { value: '2026-12-01' } })
    fireEvent.click(within(card(12)).getByRole('button', { name: '다시 계산' }))
    await waitFor(() => expect(patches(12)).toEqual([{ anchor_date: '2026-12-01' }]))
    fireEvent.change(within(card(12)).getByLabelText('확정일자 받기 날짜'), { target: { value: '2026-12-03' } })
    fireEvent.click(within(card(12)).getByRole('button', { name: '날짜 고치기' }))
    await waitFor(() => expect(last(patches(12))).toEqual({ due_date: '2026-12-03' }))
    // 전문가 확인 필요 → 공공 상담 창구 안내 (인계)
    fireEvent.click(within(card(13)).getByRole('button', { name: /전세보증보험 가입 검토/, expanded: false }))
    fireEvent.click(within(card(13)).getByRole('button', { name: '전문가에게 확인하기' }))
    const sheet = await screen.findByRole('dialog', { name: '전문가에게 확인하기' })
    expect(within(sheet).getByText('대한법률구조공단')).toBeInTheDocument()
    expect(within(sheet).getByText('☎ 132')).toBeInTheDocument()
    expect(within(sheet).queryByText('국세상담센터')).toBeNull() // 임차인에게는 임차인 창구
    expect(within(sheet).getByText(/전문 자문·대행이 아니에요/)).toBeInTheDocument()
  })

  it('알림 미리보기: 지금 확인 → 그 카드를 펼친다, 30분 뒤 → 그 기한의 스누즈를 서버에 저장', async () => {
    mockHome(() => HOME_A)
    renderApp()
    const pv = await screen.findByRole('status', { name: '기기 알림 미리보기' })
    expect(pv).toHaveTextContent('전입신고 D-3 · 11/28까지')
    expect(pv).toHaveTextContent('주민센터 또는 정부24 · 특약 ③ 기준')
    expect(within(pv).getAllByRole('button').map((b) => b.textContent)).toEqual(['지금 확인', '30분 뒤', '내일 09:00'])
    fireEvent.click(within(pv).getByRole('button', { name: '30분 뒤' }))
    await waitFor(() => expect(typeof patches(11)[0]?.snooze_until).toBe('string'))
    expect(await screen.findByText('30분 뒤에 다시 알릴게요')).toBeInTheDocument()
    fireEvent.click(within(screen.getByRole('status', { name: '기기 알림 미리보기' })).getByRole('button', { name: '지금 확인' }))
    await waitFor(() => expect(card(11).className).toContain('focus'))
    expect(within(card(11)).getByText('확정일자와 같은 날 받으세요.')).toBeInTheDocument() // 펼쳐졌다
    fireEvent.click(within(screen.getByRole('status', { name: '기기 알림 미리보기' })).getByRole('button', { name: '내일 09:00' }))
    await waitFor(() => expect(patches(11)).toHaveLength(2))
    const t = new Date(String(patches(11)[1].snooze_until))
    expect([t.getHours(), t.getMinutes()]).toEqual([9, 0])
  })

  it('기한이 없으면 서류 넣기로 안내', async () => {
    mockHome(() => ({ ...HOME_A, count: 0, band: { n: 0, title: '이번 주 처리할 기한이 없어요', sub: '놓치면 되돌리기 어려워요 · 알림 09:00' }, next: [], later: [], done: [], preview: null }))
    renderApp()
    expect(await screen.findByText('아직 기한이 없어요')).toBeInTheDocument()
    expect(screen.queryByLabelText(/처리할 기한 \d+건/)).toBeNull() // 0이면 탭 배지를 숨긴다
    // 같은 말·같은 버튼을 되풀이하지 않는다: '0건' 띠와 앱바의 '서류 넣기'는 빼고, 카드의 버튼 하나만
    expect(document.querySelector('#deadlineBand')).toBeNull()
    expect(screen.getAllByRole('button', { name: '서류 넣기' })).toHaveLength(1)
    expect(document.querySelector('#deadlinesEmpty')).toHaveTextContent('서류를 넣으면 날짜를 찾아 기한 카드로 만들어요.')
    fireEvent.click(screen.getByRole('button', { name: '서류 넣기' }))
    expect(useStore.getState().screen).toBe('doc-new')
    expect(last(callsTo('POST', '/api/events'))?.body).toEqual({ name: 'doc_add_open', props: { from: 'deadline' } })
  })
})

describe('사업주 B — 기한 달력 + 시즌', () => {
  it('이번 달 띠·시즌 일정, 내 기한에 추가, 세그먼트 칩으로 전환', async () => {
    let home = HOME_B
    mockHome(() => home, {
      'POST /api/deadlines/season': () => ok({ ...MOVE_IN, id: 31, code: 'income_tax_mid-2026-11', title: '종합소득세 중간예납', provenance: 'season' }),
      'PATCH /api/me/settings': (c) => ok({ ...ME, ...(c.body as object) }),
    })
    useStore.setState({ segment: 'B' })
    renderApp()
    expect(await screen.findByRole('heading', { name: '기한 달력' })).toBeInTheDocument()
    expect(screen.getByText('일·사업 · 11월 신고 시즌 · 다음 기한 1건')).toBeInTheDocument()
    expect(document.querySelector('#deadlineBand')).toHaveTextContent('1이번 달 처리할 기한 1건가산세·과태료 예방 · 시즌 알림 켜짐')
    expect(card(21).querySelector('.quote-box mark.hl-date')).toHaveTextContent('2026. 12. 5.')
    expect(tags(21)).toEqual(['근거 고지서의 납부기한 (가상)', '확신도 높음', '알림 09:00'])
    // 시즌 일정 (11월 신고 시즌)
    expect(screen.getByText('11월 신고 시즌')).toBeInTheDocument()
    const season = document.querySelector('#seasonList') as HTMLElement
    expect(within(season).getByText('종합소득세 중간예납')).toBeInTheDocument()
    expect(within(season).getByRole('button', { name: '넣음' })).toBeDisabled() // 이미 넣은 일정
    home = { ...HOME_B, season: HOME_B.season.map((it) => ({ ...it, added: true })) }
    fireEvent.click(within(season).getByRole('button', { name: '내 기한에 추가' }))
    await waitFor(() => expect(callsTo('POST', '/api/deadlines/season')[0].body).toEqual({ code: 'income_tax_mid-2026-11' }))
    expect(await screen.findByText('내 기한에 넣었어요')).toBeInTheDocument()
    // 세그먼트 전환: 기기 + 서버
    fireEvent.click(screen.getByRole('radio', { name: '집 계약' }))
    expect(useStore.getState().segment).toBe('A')
    await waitFor(() => expect(last(callsTo('PATCH', '/api/me/settings'))?.body).toEqual({ segment: 'A', doc_lang: 'ko', doc_level: 'easy' }))
  })
})

describe('캘린더에 넣기 (.ics) — 이 기기에서 만들고 원문은 넣지 않는다', () => {
  it('남은 기한 전부 · 카드 하나', async () => {
    mockHome(() => HOME_A)
    const made: Blob[] = []
    // jsdom 에는 내려받기 주소를 만드는 함수가 없다 — 자리만 만들어 두고 엿본다
    Object.assign(URL, { createObjectURL: URL.createObjectURL ?? (() => ''), revokeObjectURL: URL.revokeObjectURL ?? (() => undefined) })
    const url = vi.spyOn(URL, 'createObjectURL').mockImplementation((b) => (made.push(b as Blob), 'blob:x'))
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    renderApp()
    await screen.findByRole('heading', { name: '기한 카드' })
    fireEvent.click(screen.getByRole('button', { name: /캘린더에 넣기/ }))
    expect(await screen.findByText('캘린더 파일을 내려받았어요 · 4건')).toBeInTheDocument() // 다음 3건 + 더 보기 1건 (완료는 빼고)
    expect(url).toHaveBeenCalledTimes(1)
    expect(click).toHaveBeenCalledTimes(1)
    const textOf = (b: Blob) => new Promise<string>((res) => { const r = new FileReader(); r.onload = () => res(String(r.result)); r.readAsText(b) })
    const ics = await textOf(made[0])
    expect(ics.startsWith('BEGIN:VCALENDAR\r\n')).toBe(true)
    expect(ics.match(/BEGIN:VEVENT/g)).toHaveLength(4)
    expect(ics).toContain('DTSTART;VALUE=DATE:20261128')
    expect(ics).toContain('SUMMARY:전입신고 (임대차계약서 (가상 예시))')
    expect(ics).toContain('TRIGGER:-PT15H')
    expect(ics).not.toContain('전입신고를 마친다') // 원문 문장은 넣지 않는다
    expect(callsTo('POST', '/api/events').map((c) => c.body)).toContainEqual({ name: 'ics_export', props: { n: 4 } })
    // 카드 하나만
    fireEvent.click(within(card(11)).getByRole('button', { name: /전입신고/, expanded: false }))
    fireEvent.click(within(card(11)).getByRole('button', { name: '캘린더에 넣기' }))
    await waitFor(() => expect(made).toHaveLength(2))
    expect((await textOf(made[1])).match(/BEGIN:VEVENT/g)).toHaveLength(1)
  })
})

describe('발췌가 서버에 없을 때', () => {
  it('이 기기에 보관한 발췌를 채우고, 없으면 왜 없는지 알려 준다', async () => {
    const bare = { ...MOVE_IN, quote: null, hl: [] }
    mockHome(() => ({ ...HOME_A, next: [bare, { ...bare, id: 16, document_id: 9, title: '다른 기기에서 넣은 서류' }], later: [], done: [] }))
    localStorage.setItem('alss-doc-quotes', JSON.stringify({ '5': { at: 1, f: {}, d: { 'lease.move_in': { q: MOVE_IN.quote, hl: MOVE_IN.hl } } } }))
    renderApp()
    await screen.findByRole('heading', { name: '기한 카드' })
    expect(card(11).querySelector('.quote-box mark.hl-date')).toHaveTextContent('2026. 11. 28.')
    expect(card(16).querySelector('.quote-box.missing')).toHaveTextContent('원문 발췌는 서류를 넣은 기기에만 있어요')
  })
})

describe('비회원', () => {
  it('기한 화면은 로그인 안내', () => {
    mockApi({})
    useStore.setState({ tokens: null })
    renderApp()
    expect(screen.getByText('로그인하면 기한 카드를 저장하고 알림을 받을 수 있어요')).toBeInTheDocument()
    expect(callsTo('GET', '/api/deadlines')).toHaveLength(0)
  })
})
