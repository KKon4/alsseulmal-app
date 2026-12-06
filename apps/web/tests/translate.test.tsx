import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useStore } from '../src/store'
import { callsTo, fail, loginAs, ME, mockApi, ok, renderApp, resetAll, sse, TOKENS } from './helpers'

const META = ['meta', { id: 'tr_1', sources: [{ term: '폼 미쳤다', group: 'gen20', status: 'verified' }] }] as [string, unknown]
const FIELDS = ['fields', { meaning: '실력이 최고조', mood: '감탄', register: '칭찬', foreign: { lang_en_genz: "he's cooking today" }, context_hint: '' }] as [string, unknown]
const done = (o: Record<string, unknown> = {}) => ['done', { confidence: 0.82, gloss_regenerated: false, answered_by: 'llm', phrase: '오늘 물이 제대로 올랐네', ...o }] as [string, unknown]

beforeEach(() => resetAll())

describe('번역 (SSE)', () => {
  it('meta → token 여러 번 → fields → done: 토큰을 이어 붙이고 확신도·외국어 표시, id로 요청', async () => {
    mockApi({ 'POST /api/translate': () => sse([META, ['token', { text: '오늘 물이 ' }], ['token', { text: '제대로 올랐네' }], FIELDS, done()]) })
    useStore.setState({ you: { gen: 'gen50', orgs: ['org_dev'], lang: 'lang_en_genz' } })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    await waitFor(() => expect(document.querySelector('#result')?.getAttribute('data-done')).toBe('true'))
    expect(screen.getByText('오늘 물이 제대로 올랐네')).toBeInTheDocument()
    expect(screen.getByText(/실력이 최고조/)).toBeInTheDocument()
    expect(screen.getByText("he's cooking today")).toBeInTheDocument()
    expect(screen.getByText('확신도 높음 (0.82)')).toBeInTheDocument()
    const [req] = callsTo('POST', '/api/translate')
    expect(req.body).toMatchObject({ src_group_ids: [1, 4], tgt_group_ids: [2, 3, 6], input_mode: 'type', stream: true })
    expect(req.headers.get('Accept')).toBe('text/event-stream')
    expect(req.headers.get('X-Save-Original')).toBeNull()
  })

  it('상황 칩(관계·상황·분위기)은 고른 것만 요청에 실린다 (미지정은 보내지 않음)', async () => {
    mockApi({ 'POST /api/translate': () => sse([META, ['token', { text: 'x' }], FIELDS, done({ phrase: 'x' })]) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: /^관계: 미지정/ }))
    fireEvent.click(screen.getByRole('button', { name: /^분위기: 미지정/ }))
    fireEvent.click(screen.getByRole('button', { name: /^분위기: 신중/ }))
    expect(screen.getByRole('button', { name: /^관계: 팀장→팀원/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    await waitFor(() => expect(callsTo('POST', '/api/translate')).toHaveLength(1))
    const body = callsTo('POST', '/api/translate')[0].body as Record<string, unknown>
    expect(body).toMatchObject({ relation: '팀장→팀원', mood: '가벼움' })
    expect(body).not.toHaveProperty('situation')
  })

  it('한국어(lang_ko)는 tgt_group_ids에 넣지 않는다', async () => {
    mockApi({ 'POST /api/translate': () => sse([META, ['token', { text: 'x' }], FIELDS, done({ phrase: 'x' })]) })
    useStore.setState({ you: { gen: 'gen50', orgs: ['org_dev'], lang: 'lang_ko' } })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    await waitFor(() => expect(callsTo('POST', '/api/translate')).toHaveLength(1))
    expect(callsTo('POST', '/api/translate')[0].body).toMatchObject({ tgt_group_ids: [2, 3] })
  })

  it('done.phrase가 스트림 문장과 다르면(재생성) 교체 + 사전 응답 배지', async () => {
    mockApi({ 'POST /api/translate': () => sse([META, ['token', { text: '폼 미쳤다는 실력이 좋다는 뜻' }], FIELDS, done({ phrase: '물이 올랐네', gloss_regenerated: true, answered_by: 'dict' })]) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('물이 올랐네')).toBeInTheDocument()
    expect(screen.queryByText('폼 미쳤다는 실력이 좋다는 뜻')).toBeNull()
    expect(screen.getByText('사전 응답')).toBeInTheDocument()
    expect(screen.getByText('다시 생성함')).toBeInTheDocument()
  })

  it('done.error(LLM 지연)는 안내로, 확신도 낮음이면 커뮤니티에 묻기 → 질문 초안', async () => {
    loginAs()
    mockApi({
      'POST /api/translate': () => sse([META, ['token', { text: '사전 결과' }], FIELDS, done({ phrase: '사전 결과', confidence: 0.5, answered_by: 'fallback', error: { code: 'LLM_TIMEOUT', message: 'AI 응답 지연 — 사전 결과만 보여드려요' } })]),
    })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('AI 응답 지연 — 사전 결과만 보여드려요')).toBeInTheDocument()
    expect(screen.getByText('확신도 낮음 (0.50)')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /커뮤니티에 묻기/ }))
    expect(((await screen.findByRole('textbox', { name: '질문 내용' })) as HTMLTextAreaElement).value).toContain('폼 미쳤다')
  })

  it('done.phrase가 빈 문자열 + error면 잘린 문장 대신 오류 안내·힌트', async () => {
    mockApi({
      'POST /api/translate': () =>
        sse([META, ['token', { text: '오늘 물이 제대' }], FIELDS, done({ phrase: '', confidence: 0, answered_by: 'fallback', error: { code: 'LLM_TIMEOUT', message: 'AI 응답이 늦어요', hint: '잠시 후 다시 시도해 주세요' } })]),
    })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('AI 응답이 늦어요')).toBeInTheDocument()
    expect(screen.getByText('잠시 후 다시 시도해 주세요')).toBeInTheDocument()
    expect(screen.queryByText('오늘 물이 제대')).toBeNull()
    expect(screen.queryByRole('button', { name: '학습 카드에 저장' })).toBeNull()
  })

  it('토큰 뒤 error 이벤트·done 없이 끊긴 스트림도 잘린 문장을 남기지 않는다', async () => {
    let n = 0
    mockApi({
      'POST /api/translate': () =>
        ++n === 1 ? sse([META, ['token', { text: '오늘 물이' }], ['error', { code: 'LLM_ERROR', message: 'AI 오류가 났어요' }]]) : sse([META, ['token', { text: '오늘 물이' }]]),
    })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('AI 오류가 났어요')).toBeInTheDocument()
    expect(screen.queryByText('오늘 물이')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: '다시 시도' }))
    expect(await screen.findByText('응답이 중간에 끊겼어요. 다시 시도해 주세요')).toBeInTheDocument()
    expect(screen.queryByText('오늘 물이')).toBeNull()
  })

  it('웃음·이모지만 입력(400 VALIDATION_ERROR)은 서버 문구 그대로', async () => {
    mockApi({ 'POST /api/translate': () => fail(400, 'VALIDATION_ERROR', '번역할 말을 입력해 주세요 (웃음·이모지만으로는 번역할 수 없어요)') })
    useStore.setState({ text: 'ㅋㅋㅋㅋ' })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('번역할 말을 입력해 주세요 (웃음·이모지만으로는 번역할 수 없어요)')).toBeInTheDocument()
  })

  it('확신도가 높으면 커뮤니티 버튼이 없다', async () => {
    mockApi({ 'POST /api/translate': () => sse([META, ['token', { text: '물이 올랐네' }], FIELDS, done({ phrase: '물이 올랐네' })]) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    await screen.findByText('확신도 높음 (0.82)')
    expect(screen.queryByRole('button', { name: /커뮤니티에 묻기/ })).toBeNull()
  })

  it('error 이벤트만 오면 에러 상자와 다시 시도', async () => {
    mockApi({ 'POST /api/translate': () => sse([META, ['error', { code: 'VALIDATION_ERROR', message: '200자 이내로 입력해 주세요' }]]) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('200자 이내로 입력해 주세요')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '다시 시도' })).toBeInTheDocument()
  })

  it('비회원 체험 3회 초과(TRIAL_EXHAUSTED) → 로그인 시트 → 로그인 화면', async () => {
    mockApi({ 'POST /api/translate': () => fail(403, 'TRIAL_EXHAUSTED', '체험 번역 3회를 모두 썼어요') })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    const sheet = await screen.findByRole('dialog', { name: '로그인이 필요해요' })
    expect(sheet).toHaveTextContent('체험 번역 3회를 모두 썼어요')
    fireEvent.click(within(sheet).getByRole('button', { name: '로그인' }))
    expect(await screen.findByRole('button', { name: '로그인 없이 둘러보기' })).toBeInTheDocument()
    expect(screen.getByText('로그인하면 계속 쓸 수 있어요')).toBeInTheDocument()
  })

  it('체험 소진 시 직전 결과를 유지 → 저장 누르면 로그인 → X-Trial-Token 붙여 로그인 → 그 결과 자동 저장', async () => {
    let n = 0
    mockApi({
      'POST /api/translate': () => (++n === 1 ? sse([META, ['token', { text: '물이 올랐네' }], FIELDS, done({ phrase: '물이 올랐네' })]) : fail(403, 'TRIAL_EXHAUSTED', '체험 번역 3회를 모두 썼어요')),
      'POST /api/auth/login': () => ok({ user: ME, tokens: TOKENS }),
      'POST /api/translate/tr_1/save': () => ({ status: 202, body: { data: { saved_item_id: 3, job_id: 41, new_job: true }, error: null } }),
      'GET /api/jobs/41': () => ok({ id: 41, kind: 'make_cards', status: 'done', result: {} }),
    })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    await screen.findByText('확신도 높음 (0.82)')
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    const sheet = await screen.findByRole('dialog', { name: '로그인이 필요해요' })
    expect(screen.getByText('물이 올랐네')).toBeInTheDocument() // 직전 결과 유지
    fireEvent.click(within(sheet).getByRole('button', { name: '닫기' }))
    fireEvent.click(screen.getByRole('button', { name: '학습 카드에 저장' }))
    fireEvent.change(await screen.findByLabelText('이메일'), { target: { value: 'me@test.local' } })
    fireEvent.change(screen.getByLabelText('비밀번호'), { target: { value: 'password-1' } })
    fireEvent.click(screen.getByRole('button', { name: '로그인' }))
    expect(await screen.findByText('학습 카드에 저장했어요')).toBeInTheDocument()
    const [login] = callsTo('POST', '/api/auth/login')
    expect(login.headers.get('X-Trial-Token')).toBe(useStore.getState().deviceId)
    expect(callsTo('POST', '/api/translate/tr_1/save')[0].headers.get('Authorization')).toBe('Bearer acc-1')
    expect(screen.getByText('물이 올랐네')).toBeInTheDocument()
  })

  it('서버 연결 실패면 에러 상자', async () => {
    mockApi({ 'POST /api/translate': () => Promise.reject(new TypeError('fail')) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('서버에 연결할 수 없어요')).toBeInTheDocument()
  })

  it('빈 입력이면 토스트로 안내하고 호출하지 않는다', async () => {
    mockApi({})
    useStore.setState({ text: '   ' })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    expect(await screen.findByText('문장을 먼저 입력해 주세요')).toBeInTheDocument()
    expect(callsTo('POST', '/api/translate')).toHaveLength(0)
  })

  it('음성 미지원(또는 비보안 주소)이면 🎤 버튼 비활성 + 안내', () => {
    mockApi({})
    renderApp()
    expect(screen.getByRole('tab', { name: '🎤 음성' })).toBeDisabled()
    expect(screen.getByText(/음성 입력을 지원하지 않아요|HTTPS 또는 localhost/)).toBeInTheDocument()
  })

  it('비회원이 저장을 누르면 로그인 안내', async () => {
    mockApi({ 'POST /api/translate': () => sse([META, ['token', { text: '물이 올랐네' }], FIELDS, done({ phrase: '물이 올랐네' })]) })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    fireEvent.click(await screen.findByRole('button', { name: '학습 카드에 저장' }))
    expect(await screen.findByText('로그인하면 카드 저장·퀴즈 복습을 쓸 수 있어요')).toBeInTheDocument()
  })

  it('저장: POST save → job 폴링(done) → 카드 갱신 + 토스트', async () => {
    loginAs()
    let polls = 0
    mockApi({
      'POST /api/translate': () => sse([META, ['token', { text: '물이 올랐네' }], FIELDS, done({ phrase: '물이 올랐네' })]),
      'POST /api/translate/tr_1/save': () => ({ status: 202, body: { data: { saved_item_id: 3, job_id: 41, new_job: true }, error: null } }),
      'GET /api/jobs/41': () => ok({ id: 41, kind: 'cards', status: ++polls < 2 ? 'running' : 'done', result: {} }),
    })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    fireEvent.click(await screen.findByRole('button', { name: '학습 카드에 저장' }))
    expect(await screen.findByText('학습 카드에 저장했어요')).toBeInTheDocument()
    expect(polls).toBe(2)
    expect(callsTo('POST', '/api/translate/tr_1/save')[0].headers.get('Authorization')).toBe('Bearer acc-1')
  })

  it('이미 저장한 번역(new_job=false)도 기존 job을 폴링하고 "이미 저장" 안내', async () => {
    loginAs()
    mockApi({
      'POST /api/translate': () => sse([META, ['token', { text: '물이 올랐네' }], FIELDS, done({ phrase: '물이 올랐네' })]),
      'POST /api/translate/tr_1/save': () => ({ status: 202, body: { data: { saved_item_id: 3, job_id: 40, new_job: false }, error: null } }),
      'GET /api/jobs/40': () => ok({ id: 40, kind: 'make_cards', status: 'done', result: {} }),
    })
    renderApp()
    fireEvent.click(screen.getByRole('button', { name: '번역하기' }))
    fireEvent.click(await screen.findByRole('button', { name: '학습 카드에 저장' }))
    expect(await screen.findByText('이미 학습 카드에 저장했어요')).toBeInTheDocument()
    expect(callsTo('GET', '/api/jobs/40')).toHaveLength(1)
  })

  it('녹음 파일: 업로드 → 전사 job 폴링 → 입력창 채움 / 501이면 안내', async () => {
    loginAs()
    mockApi({
      'POST /api/stt/upload': () => ({ status: 202, body: { data: { job_id: 9 }, error: null } }),
      'GET /api/jobs/9': () => ok({ id: 9, kind: 'stt', status: 'done', result: { text: '회의에서 스파이크 쳤대요' } }),
    })
    renderApp()
    fireEvent.click(screen.getByRole('tab', { name: '📁 녹음' }))
    const input = document.querySelector('#filePanel input[type="file"]') as HTMLInputElement
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(['x'], '회의_1008.m4a', { type: 'audio/mp4' })] } })
    })
    await waitFor(() => expect((screen.getByRole('textbox', { name: '번역할 문장' }) as HTMLTextAreaElement).value).toBe('회의에서 스파이크 쳤대요'))
    expect(callsTo('POST', '/api/stt/upload')[0].body).toBeInstanceOf(FormData)
  })

  it('녹음 전사 미지원(501 STT_UNSUPPORTED) 안내', async () => {
    loginAs()
    mockApi({ 'POST /api/stt/upload': () => fail(501, 'STT_UNSUPPORTED', '전사 미지원') })
    renderApp()
    fireEvent.click(screen.getByRole('tab', { name: '📁 녹음' }))
    const input = document.querySelector('#filePanel input[type="file"]') as HTMLInputElement
    await act(async () => {
      fireEvent.change(input, { target: { files: [new File(['x'], 'a.mp3', { type: 'audio/mpeg' })] } })
    })
    expect(await screen.findByText(/녹음 전사를 지원하지 않아요/)).toBeInTheDocument()
  })
})
