import { beforeEach, describe, expect, it } from 'vitest'
import { api, ApiFail, errMessage } from '../src/api/client'
import { useStore } from '../src/store'
import { callsTo, fail, loginAs, ME, mockApi, ok, resetAll, TOKENS } from './helpers'

beforeEach(() => resetAll())

describe('API 클라이언트', () => {
  it('401 → refresh 한 번 → 새 토큰으로 재시도 (동시 요청도 refresh는 1번)', async () => {
    loginAs()
    mockApi({
      'POST /api/auth/refresh': () => ok({ ...TOKENS, access_token: 'acc-2', refresh_token: 'ref-2' }),
      'GET /api/me': (c) => (c.headers.get('Authorization') === 'Bearer acc-2' ? ok(ME) : fail(401, 'UNAUTHORIZED', '만료')),
      'GET /api/notifications': (c) => (c.headers.get('Authorization') === 'Bearer acc-2' ? ok([]) : fail(401, 'UNAUTHORIZED', '만료')),
    })
    const [me, notis] = await Promise.all([api.me(), api.notifications()])
    expect(me.nickname).toBe('민지')
    expect(notis).toEqual([])
    expect(callsTo('POST', '/api/auth/refresh')).toHaveLength(1)
    expect(callsTo('POST', '/api/auth/refresh')[0].body).toEqual({ refresh_token: 'ref-1' })
    expect(useStore.getState().tokens).toEqual({ access: 'acc-2', refresh: 'ref-2' })
  })

  it('refresh도 실패하면 로그아웃 상태로', async () => {
    loginAs({ screen: 'learn' })
    mockApi({
      'POST /api/auth/refresh': () => fail(401, 'INVALID_TOKEN', '만료'),
      'GET /api/cards/today': () => fail(401, 'UNAUTHORIZED', '만료'),
    })
    await expect(api.today()).rejects.toMatchObject({ status: 401 })
    const st = useStore.getState()
    expect(st.tokens).toBeNull()
    expect(st.screen).toBe('login')
    expect(st.loginNotice).toMatch(/다시 로그인/)
  })

  it('로그아웃 상태: Authorization 없이 번역에만 X-Trial-Token', async () => {
    mockApi({ 'POST /api/translate': () => ok({ id: 'tr_1' }), 'GET /api/dict': () => ok([]) })
    await api.translate({ text: 'a', src_group_ids: [1], tgt_group_ids: [2], input_mode: 'type', stream: false })
    await api.dict('')
    const [tr] = callsTo('POST', '/api/translate')
    expect(tr.headers.get('Authorization')).toBeNull()
    expect(tr.headers.get('X-Trial-Token')).toBe(useStore.getState().deviceId)
    expect(callsTo('GET', '/api/dict')[0].headers.get('X-Trial-Token')).toBeNull()
  })

  it('봉투에 data와 error가 같이 오면(LLM 지연) 둘 다 돌려준다', async () => {
    loginAs()
    mockApi({ 'POST /api/context': () => ok({ comparisons: [], recommendation: { say: 'x', why: '' } }, { code: 'LLM_TIMEOUT', message: '사전 결과만' }) })
    const r = await api.context({ text: 'a', src_group_ids: [], tgt_group_ids: [] })
    expect(r.data?.recommendation.say).toBe('x')
    expect(r.error?.code).toBe('LLM_TIMEOUT')
  })

  it('ErrorEnvelope 422, 429 Retry-After를 읽는다', async () => {
    loginAs()
    mockApi({
      'POST /api/community/questions': () => fail(422, 'VALIDATION_ERROR', 'text: 필수 항목이에요'),
      'GET /api/notifications': () => ({ status: 422, body: { detail: [] } }), // 봉투가 아닌 응답도 견딘다
      'GET /api/cards/today': () => fail(429, 'RATE_LIMITED', '요청이 너무 많아요', { 'Retry-After': '12' }),
    })
    await expect(api.ask('', 1)).rejects.toMatchObject({ status: 422, error: { code: 'VALIDATION_ERROR', message: 'text: 필수 항목이에요' } })
    await expect(api.notifications()).rejects.toMatchObject({ error: { code: 'VALIDATION_ERROR' } })
    const e = await api.today().catch((x) => x)
    expect(e).toBeInstanceOf(ApiFail)
    expect(errMessage(e)).toBe('요청이 너무 많아요 (12초 뒤 다시 시도)')
  })
})
