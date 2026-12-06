// 원문과 번역을 함께 (유저테스트 R4, docs/usertest-1128/06-quote-translation-plan.md, ADR-019)
// 근거로 보여 주는 자리(확인할 곳 · 기한 카드 · 용어 시트 · 질문 답)의 발췌 아래에 고른 언어의 번역.
// 미리 받기 · 끝 상태(통과 · 숨김 · 못 받음 · 요청이 많음) · 다시 시도 · 기기 보관과 지우기 · 한국어면 아무것도 하지 않는다
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { Excerpt } from '../src/components/Excerpt'
import { rememberQuotes } from '../src/lib/docCache'
import { i18nMisses, startI18n } from '../src/lib/i18n'
import { requestTr, resetTr, trOf } from '../src/lib/quoteTr'
import { useStore } from '../src/store'
import { DOC, HOME_A, LEASE_TEXT, SAMPLES, SAVED_DOC } from './docFixtures'
import { callsTo, fail, loginAs, ME, mockApi, ok, renderApp, resetAll, type Call } from './helpers'

const REPAIR = DOC.findings[0].quote!
const ACCOUNT = DOC.findings[1].quote!
const MOVE = '③ 임차인은 2026. 11. 28.까지 전입신고를 마친다.'
const EN: Record<string, string> = {
  [REPAIR]: '② The tenant bears all repairs and maintenance of the facilities, regardless of the reason.',
  [MOVE]: '③ The tenant completes the move-in report by 2026-11-28.',
}

/** 받은 발췌마다: 번역이 있으면 통과(날짜는 같은 색으로), 없으면 원문과 달라 숨김 — 서버(POST /docs/translate)를 흉내 낸다 */
function translator(c: Call) {
  const body = c.body as { lang: string; quotes: string[] }
  return ok({
    lang: body.lang,
    items: body.quotes.map((q) => {
      const t = EN[q]
      if (!t) return { ok: false, text: null, hl: [], reason: 'mismatch', by: 'llm' }
      const at = t.indexOf('2026-11-28')
      return { ok: true, text: t, hl: at >= 0 ? [[at, at + 10, 'date']] : [], reason: 'ok', by: 'sample' }
    }),
  })
}
const sentQuotes = (i = 0) => (callsTo('POST', '/api/docs/translate')[i].body as { quotes: string[] }).quotes
const head = (code: string) => document.querySelector(`[data-code="${code}"] .f-head`) as HTMLElement
const tick = (ms = 20) => new Promise((r) => setTimeout(r, ms))
/** 이번에 새로 넣은 화면의 말 가운데 사전에 빠진 것 (DOC 는 한국어로 점검한 결과라 서버가 준 문장은 영어 화면에서도 한국어다) */
const newMisses = () => i18nMisses().filter((m) => /번역|발췌|원문을 기준|참고용/.test(m))

beforeEach(() => resetAll({ screen: 'docs', tokens: null }))

describe('점검 결과의 발췌', () => {
  it('설명 언어가 한국어면 번역 자리도 번역 요청도 없다', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/translate': translator })
    useStore.setState({ doc: DOC, docText: LEASE_TEXT, screen: 'doc', docLang: 'ko' })
    renderApp()
    fireEvent.click(head('lease.repair_all_tenant'))
    expect(document.querySelector('.finding.open .quote-box')).toBeInTheDocument()
    expect(document.querySelector('.q-tr')).toBeNull()
    await tick()
    expect(callsTo('POST', '/api/docs/translate')).toHaveLength(0)
  })

  it('영어: 결과가 오면 확인할 곳·기한의 발췌를 한 번에 미리 받고, 펼치면 원문 아래에 AI 번역 (원문은 그대로 · 같은 색 강조)', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/translate': translator })
    useStore.setState({ doc: DOC, docText: LEASE_TEXT, screen: 'doc', docLang: 'en' })
    renderApp()
    await waitFor(() => expect(callsTo('POST', '/api/docs/translate')).toHaveLength(1))
    const want = [...new Set([...DOC.findings.map((f) => f.quote), ...DOC.deadlines.map((d) => d.quote)].filter((q): q is string => !!q))]
    expect(sentQuotes()).toEqual(want) // 한 번에, 겹치지 않게
    expect(callsTo('POST', '/api/docs/translate')[0].body).toMatchObject({ lang: 'en', doc_type: 'lease' })
    fireEvent.click(head('lease.repair_all_tenant'))
    const open = document.querySelector('.finding.open')!
    await waitFor(() => expect(open.querySelector('.q-tr')).toHaveAttribute('data-state', 'ok'))
    expect(open.querySelector('.quote-box > span[lang="ko"]')).toHaveTextContent('사유를 불문하고 모두 임차인이 부담한다') // 원문은 위에 그대로
    expect(open.querySelector('.q-tr-t')).toHaveTextContent('regardless of the reason')
    expect(open.querySelector('.q-tr-t')).toHaveAttribute('lang', 'en')
    await waitFor(() => expect(open.querySelector('.q-label.tr')).toHaveTextContent('AI translation · for reference'))
    // 원문과 달라 숨긴 번역: 까닭 한 줄 (다시 시도는 없다 — 다시 받아도 같은 검사를 거친다)
    fireEvent.click(head('lease.account_holder'))
    const open2 = document.querySelector('.finding.open')!
    await waitFor(() => expect(open2.querySelector('.q-tr')).toHaveAttribute('data-state', 'mismatch'))
    await waitFor(() => expect(open2.querySelector('.q-note')).toHaveTextContent("The translation's numbers, dates or negations didn't match the original, so we hid it."))
    expect(open2.querySelector('.q-note button')).toBeNull()
    // 체험 기한의 카드: 날짜는 번역에서도 같은 색
    fireEvent.click(document.querySelector('#doc .dl-row[data-code="lease.move_in"]')!)
    const card = document.getElementById('docDeadlineOpen')!
    await waitFor(() => expect(card.querySelector('.q-tr')).toHaveAttribute('data-state', 'ok'))
    expect(card.querySelector('.q-tr-t mark.hl-date')).toHaveTextContent('2026-11-28')
    expect(callsTo('POST', '/api/docs/translate')).toHaveLength(1) // 펼치거나 카드를 열어도 다시 부르지 않는다
    expect(newMisses()).toEqual([])
  })

  it('“어떻게 찾았나요?”에 번역이 무엇인지 한 단락 (한국어일 때는 없다)', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/translate': translator, 'GET /api/docs/types': () => ok({ types: [], rules: 53 }) })
    useStore.setState({ doc: DOC, docText: LEASE_TEXT, screen: 'doc', docLang: 'en' })
    renderApp()
    fireEvent.click(document.getElementById('btnHow')!)
    await waitFor(() => expect(document.getElementById('howTranslation')).toHaveTextContent('The Korean original is always what counts.'))
    expect(newMisses()).toEqual([])
  })

  it('못 받으면(서버 오류) 까닭 + 다시 시도 → 그 발췌만 다시 받는다 — 번역하는 중에 멈추지 않는다', async () => {
    let n = 0
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/translate': (c) => (++n === 1 ? fail(500, 'INTERNAL', '서버 오류') : translator(c)) })
    useStore.setState({ doc: DOC, docText: LEASE_TEXT, screen: 'doc', docLang: 'en' })
    renderApp()
    fireEvent.click(head('lease.repair_all_tenant'))
    const open = document.querySelector('.finding.open')!
    await waitFor(() => expect(open.querySelector('.q-tr')).toHaveAttribute('data-state', 'failed'))
    await waitFor(() => expect(open.querySelector('.q-note')).toHaveTextContent("Couldn't load the translation."))
    fireEvent.click(within(open as HTMLElement).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(open.querySelector('.q-tr')).toHaveAttribute('data-state', 'ok'))
    expect(sentQuotes(1)).toEqual([REPAIR])
  })

  it('요청이 많으면(429) 그렇게 알리고 다시 시도할 수 있다 · AI를 쓸 수 없으면 원문을 기준으로 보라고 한다', async () => {
    mockApi({
      'POST /api/docs/translate': (c) => {
        const qs = (c.body as { quotes: string[] }).quotes
        if (qs.includes(REPAIR)) return fail(429, 'RATE_LIMITED', '번역 요청이 너무 잦아요', { 'Retry-After': '30' })
        return ok({ lang: 'en', items: qs.map(() => ({ ok: false, text: null, hl: [], reason: 'off', by: 'none' })) })
      },
    })
    startI18n() // 화면의 말 옮기기 (앱에서는 App 이 켠다)
    useStore.setState({ docLang: 'en' })
    render(
      <>
        <Excerpt quote={REPAIR} tr={{ docId: null }} />
        <Excerpt quote={ACCOUNT} tr={{ docId: null, docType: 'registry' }} />
      </>,
    )
    await waitFor(() => expect(document.querySelectorAll('.q-tr[data-state="busy"]')).toHaveLength(1))
    await waitFor(() => expect(document.querySelector('.q-tr[data-state="busy"] .q-note')).toHaveTextContent('Too many translation requests right now. Please try again later.'))
    expect(document.querySelector('.q-tr[data-state="busy"] button')).toHaveTextContent('Try again')
    await waitFor(() => expect(document.querySelector('.q-tr[data-state="off"] .q-note')).toHaveTextContent("AI translation isn't available right now. Go by the original."))
    expect(document.querySelector('.q-tr[data-state="off"] button')).toBeNull()
  })

  it('번역을 붙이지 않는 자리(용어 탭의 검색 결과처럼 tr 을 주지 않은 발췌)는 영어여도 부르지 않는다', async () => {
    mockApi({ 'POST /api/docs/translate': translator })
    useStore.setState({ docLang: 'en' })
    render(<Excerpt quote={REPAIR} />)
    await tick()
    expect(document.querySelector('.q-tr')).toBeNull()
    expect(callsTo('POST', '/api/docs/translate')).toHaveLength(0)
  })
})

describe('질문 답 · 기한 탭의 발췌', () => {
  it('질문 답의 근거 원문 아래에도 번역', async () => {
    mockApi({
      'GET /api/docs/samples': () => ok(SAMPLES),
      'POST /api/docs/translate': translator,
      'POST /api/docs/qa': () => ok({ answer: 'The tenant pays for all repairs.', quotes: [{ start: 26, end: 64, text: REPAIR }], grounded: true, unknown: false, by: 'llm', note: '' }),
    })
    useStore.setState({ doc: DOC, docText: LEASE_TEXT, screen: 'doc', docLang: 'en' })
    renderApp()
    fireEvent.change(document.getElementById('docQuestion')!, { target: { value: '수리비는 누가 내나요?' } })
    fireEvent.click(document.getElementById('btnAsk')!)
    const ans = await screen.findByText('The tenant pays for all repairs.')
    const box = ans.closest('#docAnswer')!
    await waitFor(() => expect(box.querySelector('.q-tr')).toHaveAttribute('data-state', 'ok'))
    expect(box.querySelector('.q-tr-t')).toHaveTextContent('regardless of the reason')
  })

  it('기한 탭의 카드: 저장한 서류의 발췌는 한 번에 받고 그 서류 곁에 남긴다', async () => {
    loginAs()
    // 회원의 설명 언어는 서버 설정을 따른다 — 영어로 해 둔 사람
    mockApi({ 'GET /api/me': () => ok({ ...ME, doc_lang: 'en' }), 'GET /api/deadlines': () => ok(HOME_A), 'POST /api/docs/translate': translator })
    useStore.setState({ screen: 'deadlines', docLang: 'en' })
    renderApp()
    await waitFor(() => expect(document.querySelector('.dl-card[data-deadline="11"] .q-tr')).toHaveAttribute('data-state', 'ok'))
    expect(callsTo('POST', '/api/docs/translate')).toHaveLength(1) // 카드가 여럿이어도 한 번에
    expect(sentQuotes()).toContain(MOVE)
    expect(JSON.parse(localStorage.getItem('alss-doc-quotes')!)['5'].tr.en[MOVE].t).toBe(EN[MOVE])
  })
})

describe('이 기기에만 · 지우기', () => {
  it('저장한 서류의 번역은 기기에 남아 다시 열 때 부르지 않는다 · 다시 점검해도 남는다 · 로그아웃하면 모두 지운다', async () => {
    mockApi({ 'POST /api/docs/translate': translator, 'POST /api/auth/logout': () => ok({ ok: true }) })
    requestTr('en', [REPAIR], { docId: 5, docType: 'lease' })
    await waitFor(() => expect(trOf('en', REPAIR)?.s).toBe('ok'))
    expect(JSON.parse(localStorage.getItem('alss-doc-quotes')!)['5'].tr.en[REPAIR].t).toBe(EN[REPAIR])
    resetTr() // 앱을 새로 연 것처럼: 메모리는 비고 기기의 것만 남는다
    expect(trOf('en', REPAIR)).toEqual({ s: 'ok', t: EN[REPAIR], hl: [] })
    requestTr('en', [REPAIR], { docId: 5 })
    await tick()
    expect(callsTo('POST', '/api/docs/translate')).toHaveLength(1)
    rememberQuotes(SAVED_DOC) // 같은 서류를 다시 점검해도 받아 둔 번역은 그대로
    expect(JSON.parse(localStorage.getItem('alss-doc-quotes')!)['5'].tr.en[REPAIR]).toBeTruthy()
    loginAs()
    await act(() => useStore.getState().logout())
    expect(localStorage.getItem('alss-doc-quotes')).toBeNull()
    expect(trOf('en', REPAIR)).toBeUndefined()
  })

  it('로그아웃 뒤에 도착한 번역은 버린다 (화면에도 기기에도 남기지 않는다)', async () => {
    let release!: () => void
    const gate = new Promise<void>((r) => (release = r))
    mockApi({
      'POST /api/docs/translate': async (c) => {
        await gate
        return translator(c)
      },
    })
    requestTr('en', [REPAIR], { docId: 5 })
    await waitFor(() => expect(callsTo('POST', '/api/docs/translate')).toHaveLength(1))
    expect(trOf('en', REPAIR)).toEqual({ s: 'loading' })
    resetTr()
    release()
    await tick()
    expect(trOf('en', REPAIR)).toBeUndefined()
    expect(localStorage.getItem('alss-doc-quotes')).toBeNull()
  })

  it('한국어 요청 · 빈 발췌는 보내지 않고, 너무 긴 발췌는 보내지 않고 그렇다고 알린다', async () => {
    mockApi({ 'POST /api/docs/translate': translator })
    requestTr('ko', [REPAIR])
    requestTr('en', ['', null, '   '])
    requestTr('en', ['가'.repeat(2001)])
    await tick()
    expect(callsTo('POST', '/api/docs/translate')).toHaveLength(0)
    expect(trOf('en', '가'.repeat(2001))).toEqual({ s: 'no', why: 'long' })
  })
})
