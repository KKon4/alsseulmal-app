// 문서 읽기 (11주차 피벗, ADR-015): 문서 탭 → 서류 넣기(R1) → 점검 결과(R2: 위험 신호·쉬운 설명·원문 대조·근거·확신도) → 기한(R3 카드)
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useStore } from '../src/store'
import { DOC, FIXED_DATE, LEASE_TEXT, MOVE_IN, SAMPLES, SAVED_DOC } from './docFixtures'
import { callsTo, fail, loginAs, mockApi, ok, renderApp, resetAll } from './helpers'

const last = <T,>(xs: T[]): T | undefined => xs[xs.length - 1]
const analyzeBodies = () => callsTo('POST', '/api/docs/analyze').map((c) => c.body as Record<string, unknown>)

beforeEach(() => resetAll({ screen: 'docs', tokens: null }))

describe('문서 탭 → 점검 결과 (비회원 체험)', () => {
  it('예시 문서 칩 → 규칙 결과가 먼저, 확인할 곳은 접힌 줄 — 누르면 쉬운 설명 + 원문 대조 + 근거·확신도', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/analyze': () => ok(DOC) })
    renderApp()
    expect(screen.getByRole('heading', { name: '문서' })).toBeInTheDocument()
    const chips = await screen.findByLabelText('가상 예시 문서')
    // 고른 쪽(집 계약)의 예시만 먼저 — 나머지는 '다른 예시'로 접는다
    expect(within(chips).getAllByRole('button').map((b) => b.textContent)).toEqual(['임대차계약서', '다른 예시 1개'])
    fireEvent.click(within(chips).getByRole('button', { name: '다른 예시 1개' }))
    expect(within(chips).getAllByRole('button').map((b) => b.textContent)).toEqual(['임대차계약서', '부가세 납부서', '접기'])
    fireEvent.click(within(chips).getByRole('button', { name: '임대차계약서' }))
    expect(await screen.findByRole('heading', { name: '임대차계약서 (가상 예시)' })).toBeInTheDocument()
    expect(analyzeBodies()[0]).toEqual({ text: LEASE_TEXT, source: 'sample', sample: 'lease', doc_type: null, lang: 'ko', level: 'easy', segment: 'A', llm: false })
    expect(callsTo('POST', '/api/docs/analyze')[0].headers.get('X-Trial-Token')).toBeTruthy() // 비회원 체험
    expect(analyzeBodies()).toHaveLength(1) // 서버에 LLM이 꺼져 있으면 AI 단계는 부르지 않는다
    expect(screen.getByText('임대차계약서 · 예시 문서 · 체험 · 저장 안 됨')).toBeInTheDocument()
    expect(screen.getByText(/가상 예시 문서예요/)).toBeInTheDocument()
    expect(screen.getByText(DOC.summary)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '위험 높음 2' })).toBeInTheDocument() // 숫자는 누르는 칩
    expect(document.getElementById('docViewpoint')).toHaveTextContent('세입자 입장에서 봤어요')
    expect(document.getElementById('findingsWhy')).toHaveTextContent('잘못됐다는 뜻이 아니에요 — 한 번 더 볼 곳이에요.')
    // 처음에는 아무것도 펴지 않는다 — 제목만 훑고 눌러서 편다
    expect(document.querySelector('.finding.open')).toBeNull()
    const first = document.querySelector('[data-code="lease.repair_all_tenant"]') as HTMLElement
    fireEvent.click(within(first).getByRole('button', { name: /모든 수리비를 임차인이 내도록/ }))
    // 쉬운 설명(첫 문장 굵게) + 원문 발췌(결정적 디테일 강조) + 확인할 것 + 근거 + 확신도
    expect(first.querySelector('.f-explain .lead')).toHaveTextContent(/전부 세입자가 내라고 해요/)
    const quote = first.querySelector('.quote-box')!
    expect(quote).toHaveTextContent('[가상 예시 원문] ② 시설물의 수리 및 수선은 사유를 불문하고 모두 임차인이 부담한다.')
    expect([...quote.querySelectorAll('mark')].map((m) => [m.textContent, m.className])).toEqual([
      ['및', 'hl hl-conj'],
      ['모두', 'hl hl-qty'],
    ])
    expect(within(first).getByText(/큰 수리도 제가 내나요/)).toBeInTheDocument()
    expect(within(first).getByText('근거 특약 ② (원문) · 민법 제623조(임대인의 수선 의무)')).toBeInTheDocument()
    expect(within(first).getByText('확신도 높음')).toBeInTheDocument()
    // 다른 항목을 누르면 그것이 펼쳐지고 앞의 것은 접힌다 (한 번에 하나)
    const second = document.querySelector('[data-code="lease.account_holder"]') as HTMLElement
    expect(within(second).queryByText(/박타인으로 적혀 있어요/)).toBeNull()
    fireEvent.click(within(second).getByRole('button', { name: /예금주가 임대인과 달라 보여요/ }))
    expect(within(second).getByText(/박타인으로 적혀 있어요/)).toBeInTheDocument()
    expect(document.querySelectorAll('.finding.open')).toHaveLength(1)
    // 서명·납부 전 체크는 확인할 곳 바로 아래, 누르는 체크
    const check = screen.getByRole('checkbox', { name: '보증금을 보내는 계좌의 예금주가 임대인 본인인지' })
    expect(document.getElementById('docChecklist')).toHaveTextContent('서명·납부 전 체크 0/1')
    fireEvent.click(check)
    expect(check).toHaveAttribute('aria-checked', 'true')
    expect(document.getElementById('docChecklist')).toHaveTextContent('서명·납부 전 체크 1/1')
    expect(screen.getByText(/전문 자문·대행이 아니|자문이나 대행이 아니며/)).toBeInTheDocument() // 면책
  })

  it('이 서류에서 찾은 기한: 한 줄씩 — 줄을 누르면 카드(출처에 따라 근거·확신도 / 확인 필요 / 전문가 확인 필요), 비회원은 로그인해야 저장', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/analyze': () => ok(DOC) })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '임대차계약서' }))
    await screen.findByRole('heading', { name: '임대차계약서 (가상 예시)' })
    const rows = [...document.querySelectorAll('#doc .dl-row')]
    expect(rows.map((r) => r.getAttribute('data-code'))).toEqual(['lease.move_in', 'lease.fixed_date', 'lease.guarantee'])
    expect(rows[0]).toHaveTextContent('전입신고11/28(토)까지D-3') // 원문에 적힌 날짜 — '확인 필요' 없음
    expect(rows[1].querySelector('.dtag')).toHaveTextContent('확인 필요') // 원문에 없는 날짜
    expect(document.querySelector('#doc .dl-card')).toBeNull() // 자세한 카드는 누를 때만
    fireEvent.click(rows[0])
    const move = document.querySelector('[data-deadline="lease.move_in"]') as HTMLElement
    expect(move).toHaveAttribute('data-provenance', 'sourced')
    expect(within(move).getByText('D-3')).toBeInTheDocument()
    expect(move.querySelector('.dl-meta')).toHaveTextContent('11/28(토)까지 · 주민센터 또는 정부24')
    expect(move.querySelector('.quote-box mark.hl-date')).toHaveTextContent('2026. 11. 28.') // 원문 발췌 + 날짜 강조
    expect([...move.querySelectorAll('.dtag')].map((t) => t.textContent)).toEqual(['근거 특약 ③ (가상)', '확신도 높음'])
    expect(within(move).getByRole('checkbox', { name: '전입신고 완료' })).toBeDisabled() // 저장되지 않은 기한은 체크할 수 없다
    fireEvent.click(rows[1])
    const fixed = document.querySelector('[data-deadline="lease.fixed_date"]') as HTMLElement
    expect(document.querySelector('[data-deadline="lease.move_in"]')).toBeNull() // 한 번에 하나
    expect(fixed.querySelector('.quote-box')).toBeNull() // 원문에 없는 날짜 → 발췌 없이 "확인 필요"
    expect([...fixed.querySelectorAll('.dtag')].map((t) => t.textContent)).toEqual(['확인 필요'])
    fireEvent.click(rows[2])
    const g = document.querySelector('[data-deadline="lease.guarantee"]') as HTMLElement
    expect([...g.querySelectorAll('.dtag')].map((t) => t.textContent)).toEqual(['전문가 확인 필요', '확신도 낮음'])
    fireEvent.click(screen.getByRole('button', { name: '로그인하고 기한 카드로 저장 · 알림 받기' }))
    expect(useStore.getState()).toMatchObject({ screen: 'login', afterLogin: 'deadlines' })
    expect(useStore.getState().pendingDoc).toMatchObject({ source: 'sample', sample: 'lease' }) // 로그인 직후 저장할 서류
  })

  it('AI 단계: 규칙 결과를 먼저 보여 주고 llm=true 로 한 번 더 불러 합친다 (원문 대조를 통과한 한마디)', async () => {
    const withAi = {
      ...DOC,
      llm: { available: true, used: true, note: 'AI가 쉬운 설명과 추가 발견을 더했어요.' },
      findings: [{ ...DOC.findings[0], ai_note: '이 계약에서는 보일러·배관 수리비도 임차인이 내게 돼요.' }, DOC.findings[1]],
    }
    let n = 0
    mockApi({
      'GET /api/docs/samples': () => ok(SAMPLES),
      'POST /api/docs/analyze': () => ok(++n === 1 ? { ...DOC, llm: { available: true, used: false, note: '' } } : withAi),
    })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '임대차계약서' }))
    await screen.findByRole('heading', { name: '임대차계약서 (가상 예시)' })
    await waitFor(() => expect(analyzeBodies()).toHaveLength(2))
    expect(analyzeBodies()[1]).toMatchObject({ llm: true, doc_id: null, sample: 'lease' })
    expect(await screen.findByText('AI가 쉬운 설명과 추가 발견을 더했어요.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /모든 수리비를 임차인이 내도록/ }))
    expect(screen.getByText('이 계약에서는 보일러·배관 수리비도 임차인이 내게 돼요.')).toBeInTheDocument()
    expect(screen.getByText('AI · 원문 대조 통과')).toBeInTheDocument()
    expect(screen.getByText('AI가 쉬운 설명과 추가 발견을 더했어요.')).toBeInTheDocument()
    expect(useStore.getState().docAi).toBe('done')
  })

  it('원문 전체 대조: 발췌의 “원문에서 보기”로 그 문장에, 표시한 문장을 누르면 그 항목으로, 질문은 근거 원문과 함께', async () => {
    mockApi({
      'GET /api/docs/samples': () => ok(SAMPLES),
      'POST /api/docs/analyze': () => ok(DOC),
      'POST /api/docs/qa': () =>
        ok({ answer: '전입신고는 2026. 11. 28.까지 해야 해요.', quotes: [{ start: 65, end: 98, text: MOVE_IN.quote }], grounded: true, unknown: false, by: 'llm', note: '' }),
    })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '임대차계약서' }))
    await screen.findByRole('heading', { name: '임대차계약서 (가상 예시)' })
    expect(screen.queryByLabelText('원문 전체')).toBeNull() // 원문 전체는 접혀 있다
    fireEvent.click(screen.getByRole('button', { name: /모든 수리비를 임차인이 내도록/ }))
    fireEvent.click(screen.getByRole('button', { name: '원문에서 보기 ›' }))
    const full = screen.getByLabelText('원문 전체')
    expect(full.querySelector('mark.jump')).toHaveTextContent(DOC.findings[0].quote!) // 그 문장을 짚는다
    expect(screen.getByRole('button', { name: /원문 전체/ })).toHaveAttribute('aria-expanded', 'true')
    const marks = [...full.querySelectorAll('mark')]
    expect(marks.map((m) => m.textContent)).toEqual([DOC.findings[0].quote, DOC.findings[1].quote])
    expect(full).toHaveTextContent('③ 임차인은 2026. 11. 28.까지 전입신고를 마친다.')
    fireEvent.click(marks[1])
    expect(within(document.querySelector('[data-code="lease.account_holder"]') as HTMLElement).getByText(/박타인으로 적혀 있어요/)).toBeInTheDocument()
    // 질문 (타이핑)
    fireEvent.change(screen.getByLabelText('서류에 대한 질문'), { target: { value: '전입신고는 언제까지인가요?' } })
    fireEvent.click(screen.getByRole('button', { name: '물어보기' }))
    const ans = await screen.findByText('전입신고는 2026. 11. 28.까지 해야 해요.')
    expect(ans.closest('#docAnswer')).toHaveAttribute('data-grounded', 'true')
    expect(ans.closest('#docAnswer')!.querySelector('.quote-box')).toHaveTextContent('근거 원문 ③ 임차인은 2026. 11. 28.까지 전입신고를 마친다.')
    expect(callsTo('POST', '/api/docs/qa')[0].body).toEqual({ text: LEASE_TEXT, question: '전입신고는 언제까지인가요?', doc_type: 'lease', lang: 'ko', level: 'easy' })
  })

  it('체험 횟수를 다 쓰면 로그인 안내 시트', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/analyze': () => fail(403, 'TRIAL_EXHAUSTED', '체험은 하루 3건까지예요') })
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '임대차계약서' }))
    expect(await screen.findByText('체험은 하루 3건까지예요')).toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: '로그인이 필요해요' })).toBeInTheDocument()
    expect(useStore.getState().screen).toBe('docs')
  })
})

describe('서류 넣기 (R1)', () => {
  it("문서 화면: 할 일은 '서류 넣기' 하나 — 넣는 방법은 설명글이 아니라 따로 누르는 버튼 4개", async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES) })
    renderApp()
    const card = document.getElementById('addCard')!
    expect(within(card).getByRole('heading', { name: '서류 넣기' })).toBeInTheDocument()
    expect([...card.querySelectorAll('.way span')].map((e) => e.textContent)).toEqual(['촬영·사진', 'PDF·파일', '붙여넣기', '말로 입력'])
    expect(card.querySelector('p')).toBeNull() // 설명글 없음
    expect(document.querySelector('#docs [data-go="doc-new"]')).toBeNull() // 같은 일을 하는 버튼을 되풀이하지 않는다
    expect(document.querySelector('#docs .appbar .sub')).toBeNull()
    expect(document.getElementById('docs')!.textContent).not.toMatch(/서류를 넣어 보세요|찍거나 붙여넣으면|Ctrl/)
    expect(await screen.findByText('예시로 해 보기')).toBeInTheDocument()
  })

  it('문서 화면의 붙여넣기 버튼 → 서류 넣기 화면의 입력 칸으로 → 문서 종류·언어·수준(접혀 있다)을 펴서 고르고 점검', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/analyze': () => ok(DOC) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '붙여넣기' }))
    expect(await screen.findByRole('heading', { name: '서류 넣기' })).toBeInTheDocument()
    expect(last(callsTo('POST', '/api/events'))?.body).toEqual({ name: 'doc_add_open', props: { from: 'way' } })
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText('서류 내용'))) // 붙여넣을 칸으로
    expect(await screen.findByText('‘서류 내용’ 칸에 직접 붙여넣어 주세요')).toBeInTheDocument() // 클립보드를 못 읽는 환경
    for (const m of ['촬영·사진', 'PDF·파일', '붙여넣기', '말로 입력']) expect(screen.getByRole('button', { name: m })).toBeInTheDocument()
    expect(document.querySelector('#doc-new [data-sample]')).toBeNull() // 예시 칩은 문서 화면에만
    fireEvent.change(screen.getByLabelText('서류 내용'), { target: { value: '  납부기한: 2026. 12. 5. 납부할 세액 금 10,000원  ' } })
    const fold = screen.getByRole('button', { name: /문서 종류 · 설명/ })
    expect(fold).toHaveTextContent('자동 인식 · 한국어 · 쉬운 말')
    expect(screen.queryByRole('radio', { name: '세금 고지서' })).toBeNull()
    fireEvent.click(fold)
    fireEvent.click(screen.getByRole('radio', { name: '세금 고지서' }))
    fireEvent.click(screen.getByRole('radio', { name: '자세히' }))
    expect(fold).toHaveTextContent('세금 고지서 · 한국어 · 자세히')
    // 설명 언어를 English 로 바꾸면 화면의 틀도 그 자리에서 영어로 (언어 이름은 옮기지 않는다)
    fireEvent.click(screen.getByRole('radio', { name: 'English' }))
    await waitFor(() => expect(fold).toHaveTextContent('Tax bill · English · Detailed'))
    expect(screen.getByRole('heading', { name: 'Add a document' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: '한국어' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    await waitFor(() => expect(analyzeBodies()).toHaveLength(1))
    expect(analyzeBodies()[0]).toEqual({ text: '납부기한: 2026. 12. 5. 납부할 세액 금 10,000원', source: 'paste', sample: null, doc_type: 'tax_notice', lang: 'en', level: 'detail', segment: 'A', llm: false })
    await waitFor(() => expect(useStore.getState().screen).toBe('doc'))
  })

  it('붙여넣기 버튼: 클립보드를 읽을 수 있으면 바로 채운다', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES) })
    vi.stubGlobal('navigator', { ...navigator, clipboard: { readText: () => Promise.resolve('납부기한: 2026. 12. 5.까지') } })
    try {
      renderApp()
      fireEvent.click(screen.getByRole('button', { name: '붙여넣기' }))
      await waitFor(() => expect(screen.getByLabelText('서류 내용')).toHaveValue('납부기한: 2026. 12. 5.까지'))
      expect(screen.getByRole('button', { name: '점검하기' })).toHaveAttribute('data-ready', 'true')
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('내용 없이 점검하기를 누르면: 말없이 막지 않고 “서류 내용을 먼저 넣어 주세요” + 넣는 방법을 짚는다', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/analyze': () => ok(DOC) })
    useStore.setState({ screen: 'doc-new' })
    renderApp()
    const btn = screen.getByRole('button', { name: '점검하기' })
    expect(btn).toBeEnabled()
    expect(btn).toHaveAttribute('data-ready', 'false')
    expect(screen.queryByRole('alert')).toBeNull()
    fireEvent.click(btn)
    expect(screen.getByRole('alert')).toHaveTextContent('서류 내용을 먼저 넣어 주세요')
    expect(document.getElementById('newWays')).toHaveClass('nudge')
    expect(document.activeElement).toBe(screen.getByLabelText('서류 내용'))
    expect(analyzeBodies()).toHaveLength(0)
    expect(useStore.getState().screen).toBe('doc-new')
    fireEvent.change(screen.getByLabelText('서류 내용'), { target: { value: '납부기한: 2026. 12. 5.' } })
    expect(screen.queryByRole('alert')).toBeNull()
    expect(btn).toHaveAttribute('data-ready', 'true')
    expect(screen.getByText(`${'납부기한: 2026. 12. 5.'.length}자 · 일부만 넣으면 빠진 내용은 알 수 없어요`)).toBeInTheDocument()
  })

  it('문서 화면의 PDF·파일 버튼 → 고른 글 파일을 이 기기에서 읽어 한 번에 점검 결과까지 (점검하기를 한 번 더 누르게 하지 않는다)', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES), 'POST /api/docs/analyze': () => ok({ ...DOC, sample: false, source: 'pdf', title: '공문 · 11/28' }) })
    renderApp()
    expect(useStore.getState().screen).toBe('docs')
    const text = '가상구청\n제목: 과태료 부과 사전통지\n의견 제출 기한: 2026. 12. 15.까지'
    fireEvent.change(screen.getByLabelText('서류 파일'), { target: { files: [new File([text], '공문.txt', { type: 'text/plain' })] } })
    await waitFor(() => expect(useStore.getState().screen).toBe('doc'))
    expect(analyzeBodies()[0]).toMatchObject({ text, source: 'pdf', sample: null, doc_type: null })
    expect(document.getElementById('readNote')).toHaveTextContent('글 파일에서 읽었어요. 날짜·금액은 원본과 맞춰 보세요.')
    expect(useStore.getState().docIntent).toBeNull() // 한 번 쓰고 비운다
    expect(callsTo('POST', '/api/docs/extract')).toHaveLength(0) // 글 파일은 이 기기에서
    expect(callsTo('POST', '/api/events').map((c) => c.body)).toContainEqual({ name: 'doc_extract', props: { method: 'text', pages: 0, ok: true } })
  })

  it('워드(.docx)·한글(.hwpx)도 이 기기에서 풀어 읽고 바로 점검 · 글자 인식이 아닌 PDF 도 바로 점검 · 옛 한글(.hwp)은 다른 형식으로 저장하라고 알린다', async () => {
    const { docx, hwpx } = await import('./officeFixtures')
    mockApi({
      'GET /api/docs/samples': () => ok(SAMPLES),
      'POST /api/docs/analyze': () => ok({ ...DOC, sample: false, source: 'pdf' }),
      'POST /api/docs/extract': () => ok({ text: LEASE_TEXT, pages: 1, method: 'pdf_text', confidence: 1, warnings: [] }),
    })
    useStore.setState({ screen: 'doc-new' })
    renderApp()
    fireEvent.change(screen.getByLabelText('서류 파일'), { target: { files: [new File([await docx(LEASE_TEXT)], '계약서.docx')] } })
    await waitFor(() => expect(analyzeBodies()).toHaveLength(1))
    expect(analyzeBodies()[0]).toMatchObject({ text: LEASE_TEXT, source: 'pdf' })
    await waitFor(() => expect(document.getElementById('readNote')).toHaveTextContent('워드 파일에서 글자를 읽었어요.'))
    useStore.getState().go('doc-new')
    fireEvent.change(await screen.findByLabelText('서류 파일'), { target: { files: [new File([await hwpx(LEASE_TEXT)], '계약서.hwpx')] } })
    await waitFor(() => expect(analyzeBodies()).toHaveLength(2))
    expect(analyzeBodies()[1].text).toBe(LEASE_TEXT)
    await waitFor(() => expect(document.getElementById('readNote')).toHaveTextContent('한글 파일에서 글자를 읽었어요.'))
    expect(callsTo('POST', '/api/docs/extract')).toHaveLength(0) // 워드·한글은 서버로 올리지 않는다
    // 글자가 든 PDF: 서버가 글자만 읽는다 → 알릴 것이 없으면 바로 점검
    useStore.getState().go('doc-new')
    fireEvent.change(await screen.findByLabelText('서류 파일'), { target: { files: [new File([new Uint8Array([0x25, 0x50, 0x44, 0x46])], '계약서.pdf', { type: 'application/pdf' })] } })
    await waitFor(() => expect(analyzeBodies()).toHaveLength(3))
    await waitFor(() => expect(document.getElementById('readNote')).toHaveTextContent('PDF에 든 글자를 그대로 읽었어요(1쪽). 날짜·금액은 원본과 맞춰 보세요.'))
    // 옛 한글: 읽지 못한다고, 무엇으로 저장하면 되는지
    useStore.getState().go('doc-new')
    fireEvent.change(await screen.findByLabelText('서류 파일'), { target: { files: [new File([new Uint8Array([0xd0, 0xcf, 0x11, 0xe0])], '계약서.hwp')] } })
    expect(await screen.findByText(/HWPX·DOCX 또는 PDF로 저장해서 넣거나/)).toBeInTheDocument()
    expect(analyzeBodies()).toHaveLength(3)
  })

  it('문서 화면의 말로 입력 버튼 → 서류 넣기 화면에서 바로 듣기 (안 되는 브라우저면 그렇다고 알린다)', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '말로 입력' }))
    expect(useStore.getState().screen).toBe('doc-new')
    expect(await screen.findByText(/이 브라우저는 음성 입력을 지원하지 않아요/)).toBeInTheDocument()
  })

  it('사진 → 글자 인식 결과를 먼저 보여 주고(고칠 수 있게) 점검, 인식이 안 되는 서버면 붙여넣기 안내', async () => {
    let supported = true
    mockApi({
      'GET /api/docs/samples': () => ok(SAMPLES),
      'POST /api/docs/extract': () =>
        supported
          ? ok({ text: '납부기한: 2026. 12. 5.', pages: 1, method: 'ocr', confidence: 0.82, warnings: [] })
          : { status: 501, body: { data: null, error: { code: 'OCR_UNSUPPORTED', message: '이 서버는 사진에서 글자를 읽지 못해요', hint: '서류 내용을 붙여넣거나 말로 입력해 주세요' } } },
      'POST /api/docs/analyze': () => ok(DOC),
    })
    useStore.setState({ screen: 'doc-new' })
    renderApp()
    const photo = screen.getByLabelText('서류 사진') as HTMLInputElement
    expect(photo).toHaveAttribute('capture', 'environment') // 휴대폰에서는 바로 카메라
    const file = new File([new Uint8Array([0x89, 0x50])], 'scan.png', { type: 'image/png' })
    fireEvent.change(photo, { target: { files: [file] } })
    await waitFor(() => expect(screen.getByLabelText('서류 내용')).toHaveValue('납부기한: 2026. 12. 5.'))
    expect(callsTo('POST', '/api/docs/extract')[0].body).toBeInstanceOf(FormData)
    expect(screen.getByText(/사진에서 읽은 글자예요\(인식 신뢰도 82%\)/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '점검하기' }))
    await waitFor(() => expect(analyzeBodies()[0]).toMatchObject({ source: 'photo', text: '납부기한: 2026. 12. 5.' }))
    // 글자 인식을 못 하는 서버: 오류 대신 다른 방법 안내 (실패해도 계속)
    supported = false
    useStore.getState().go('doc-new')
    fireEvent.change(await screen.findByLabelText('서류 사진'), { target: { files: [file] } })
    expect(await screen.findByText('이 서버는 사진에서 글자를 읽지 못해요 · 서류 내용을 붙여넣거나 말로 입력해 주세요')).toBeInTheDocument()
  })

  it('말로 입력: 음성 인식이 안 되는 환경이면 이유를 알려 준다 (타이핑으로 계속)', async () => {
    mockApi({ 'GET /api/docs/samples': () => ok(SAMPLES) })
    useStore.setState({ screen: 'doc-new' })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: /말로 입력/ }))
    expect(await screen.findByText(/음성 입력을 지원하지 않아요|HTTPS 또는 localhost/)).toBeInTheDocument()
    expect(screen.getByLabelText('서류 내용')).toBeEnabled()
  })
})

describe('회원: 저장·기기 발췌·삭제', () => {
  it('점검하면 결과가 저장되고 발췌는 이 기기에 보관 → 다시 열면 서버가 주지 않은 발췌를 기기에서 채운다', async () => {
    const fromServer = { ...SAVED_DOC, text: null, findings: SAVED_DOC.findings.map((f) => ({ ...f, quote: null, hl: [], start: null, end: null })), deadlines: [{ ...MOVE_IN, quote: null, hl: [] }, FIXED_DATE] }
    mockApi({
      'GET /api/docs/samples': () => ok(SAMPLES),
      'POST /api/docs/analyze': () => ok(SAVED_DOC),
      'GET /api/docs': () => ok([{ id: 5, title: '임대차계약서 (가상 예시)', doc_type: 'lease', doc_type_label: '임대차계약서', source: 'sample', sample: true, high: 2, findings: 2, deadlines: 3, next_due: '2026-11-28', created_at: '2026-11-25T03:00:00Z' }]),
      'GET /api/docs/5': () => ok(fromServer),
      'GET /api/deadlines': () => fail(404, 'NOT_MOCKED', '-'),
    })
    loginAs()
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: '임대차계약서' }))
    await screen.findByText('임대차계약서 · 예시 문서 · 결과 저장됨')
    const cache = JSON.parse(localStorage.getItem('alss-doc-quotes')!)
    expect(Object.keys(cache)).toEqual(['5'])
    expect(cache['5'].d['lease.move_in'].q).toBe(MOVE_IN.quote) // 발췌만 — 문서 전문은 기기에도 남기지 않는다
    expect(JSON.stringify(cache)).not.toContain('주택임대차표준계약서')
    // 서명·납부 전 체크의 표시는 이 기기에만 남는다 (서버로 보내지 않는다)
    fireEvent.click(screen.getByRole('checkbox', { name: '보증금을 보내는 계좌의 예금주가 임대인 본인인지' }))
    expect(JSON.parse(localStorage.getItem('alss-doc-checks')!)['5'].on).toEqual([0])
    expect(callsTo('PATCH', '/api/me/settings')).toHaveLength(0)
    // 저장한 서류의 기한 줄을 누르면 기한 탭의 그 카드로
    expect(screen.getByRole('button', { name: /기한 탭에서 보기/ })).toBeInTheDocument()
    // 문서 탭 → 목록 → 다시 열기 (서버 응답에는 원문·발췌가 없다)
    fireEvent.click(screen.getByRole('button', { name: '뒤로' }))
    const item = await screen.findByText('임대차계약서 · 위험 높음 2곳 · 확인할 곳 2곳 · 남은 기한 3건')
    useStore.setState({ doc: null, docText: '' })
    fireEvent.click(item)
    await screen.findByText('임대차계약서 · 예시 문서 · 결과 저장됨')
    fireEvent.click(screen.getByRole('button', { name: /모든 수리비를 임차인이 내도록/ }))
    expect(document.querySelector('[data-code="lease.repair_all_tenant"] .quote-box')).toHaveTextContent('② 시설물의 수리 및 수선은') // 기기에서 채운 발췌
    expect(screen.getByRole('checkbox', { name: '보증금을 보내는 계좌의 예금주가 임대인 본인인지' })).toHaveAttribute('aria-checked', 'true') // 이 기기의 체크 표시
    expect(screen.getByText(/원문은 저장하지 않아 지금은 볼 수 없어요/)).toBeInTheDocument()
    expect(screen.queryByLabelText('서류에 대한 질문')).toBeNull() // 원문이 없으면 물어볼 칸도 없다
    fireEvent.click(document.querySelector('#doc .dl-row[data-code="lease.move_in"]')!)
    expect(useStore.getState()).toMatchObject({ screen: 'deadlines', focusDeadline: 11 })
  })

  it('문서를 지우면 DELETE + 기기의 발췌도 지운다', async () => {
    localStorage.setItem('alss-doc-quotes', JSON.stringify({ '5': { at: 1, f: {}, d: { 'lease.move_in': { q: MOVE_IN.quote, hl: [] } } } }))
    let docs = [{ id: 5, title: '임대차계약서 (가상 예시)', doc_type: 'lease', doc_type_label: '임대차계약서', source: 'sample', sample: true, high: 0, findings: 2, deadlines: 3, next_due: null, created_at: '2026-11-25T03:00:00Z' }]
    mockApi({
      'GET /api/docs/samples': () => ok(SAMPLES),
      'GET /api/docs': () => ok(docs),
      'DELETE /api/docs/5': () => ((docs = []), ok({ ok: true })),
    })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    loginAs()
    renderApp()
    localStorage.setItem('alss-doc-checks', JSON.stringify({ '5': { at: 1, on: [0] } }))
    fireEvent.click(await screen.findByRole('button', { name: '임대차계약서 (가상 예시) 지우기' }))
    expect(window.confirm).toHaveBeenCalledWith('“임대차계약서 (가상 예시)”을(를) 지울까요? 확인할 곳과 기한 카드도 함께 지워져요.')
    await waitFor(() => expect(callsTo('DELETE', '/api/docs/5')).toHaveLength(1))
    // 서류가 없어지면 빈 목록 대신 이용 순서 세 걸음
    await waitFor(() => expect(document.getElementById('howSteps')).not.toBeNull())
    expect(document.querySelector('.doc-item')).toBeNull()
    expect(document.getElementById('docList')).toBeNull()
    expect(JSON.parse(localStorage.getItem('alss-doc-quotes')!)).toEqual({})
    expect(JSON.parse(localStorage.getItem('alss-doc-checks')!)).toEqual({})
  })

  it('체험으로 점검한 서류는 로그인 직후 저장된다', async () => {
    mockApi({ 'POST /api/docs/analyze': () => ok(SAVED_DOC), 'GET /api/docs/samples': () => ok(SAMPLES) })
    useStore.setState({ pendingDoc: { text: LEASE_TEXT, source: 'paste' } })
    loginAs()
    await useStore.getState().afterAuth({ ...(await import('./helpers')).ME })
    await waitFor(() => expect(analyzeBodies()).toHaveLength(1))
    expect(callsTo('POST', '/api/docs/analyze')[0].headers.get('Authorization')).toBe('Bearer acc-1')
    await waitFor(() => expect(useStore.getState().toast.msg).toBe('기한 카드에 저장했어요'))
    expect(useStore.getState().pendingDoc).toBeNull()
    expect(useStore.getState().screen).toBe('docs') // 화면은 옮기지 않는다
  })
})
