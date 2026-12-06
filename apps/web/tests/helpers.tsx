// 테스트 공용: fetch 목(메서드+경로), SSE 응답, 스토어·쿼리 초기화, 로그인 상태
import { render } from '@testing-library/react'
import { vi } from 'vitest'
import App from '../src/App'
import type { MeOut } from '../src/api/client'
import { queryClient } from '../src/queryClient'
import { useStore, type State } from '../src/store'
import { features } from '../src/lib/features'
import { resetTr } from '../src/lib/quoteTr'
import { timing } from '../src/lib/timing'

export const GROUPS = [
  { id: 1, axis: 'gen', code: 'gen20', label: '20대' },
  { id: 2, axis: 'gen', code: 'gen50', label: '50대+' },
  { id: 3, axis: 'org', code: 'org_dev', label: '개발팀' },
  { id: 4, axis: 'org', code: 'org_new', label: '신입/이직' },
  { id: 5, axis: 'lang', code: 'lang_ko', label: '한국어' },
  { id: 6, axis: 'lang', code: 'lang_en_genz', label: 'English (Gen Z)' },
]

export const ME: MeOut = {
  id: 7,
  email: 'me@test.local',
  nickname: '민지',
  email_verified: true,
  my: { gen: 'gen20', orgs: ['org_new'], lang: null },
  target: { gen: 'gen50', orgs: ['org_dev'], lang: null },
  save_original: false,
  notify: { learn: true, learn_time: '09:00', transcribe: true, answer: true, os: false, snooze_until: null, deadline: true, deadline_time: '09:00', season: true },
  subscription: 'free',
  levels: [{ group: 'gen20', level: 2, points: 40, certified: true, suspended_until: null, next_level_points: 100, adoptions_to_next: 6 }],
  stats: { saved: 12, streak: 7, adopted: 3 },
  segment: 'A',
  doc_lang: 'ko',
  doc_level: 'easy',
}

export const TOKENS = { access_token: 'acc-1', refresh_token: 'ref-1', token_type: 'bearer' as const, expires_in: 900 }

export type Call = { method: string; url: string; path: string; headers: Headers; body: unknown }
export let calls: Call[] = []

type Reply = { status?: number; body?: unknown; headers?: Record<string, string>; response?: Response } | Response
type Handler = (c: Call) => Reply | Promise<Reply>
export const ok = (data: unknown, error: unknown = null) => ({ body: { data, error } })
export const fail = (status: number, code: string, message: string, extra: Record<string, string> = {}) => ({
  status,
  body: { data: null, error: { code, message, hint: null } },
  headers: extra,
})

/** routes: { 'GET /api/groups': handler, 'POST /api/translate': handler } — 경로는 쿼리 제외 정확 일치 */
export function mockApi(routes: Record<string, Handler>, opts: { defaults?: boolean } = {}) {
  calls = []
  const all: Record<string, Handler> = {
    ...(opts.defaults === false
      ? {}
      : {
          'GET /api/groups': () => ok(GROUPS),
          'GET /api/me': () => ok(ME),
          'GET /api/notifications': () => ok([]),
        }),
    ...routes,
  }
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    const path = url.split('?')[0]
    const method = (init?.method ?? 'GET').toUpperCase()
    let body: unknown = undefined
    if (typeof init?.body === 'string') body = JSON.parse(init.body)
    else if (init?.body) body = init.body
    const call: Call = { method, url, path, headers: new Headers(init?.headers), body }
    calls.push(call)
    const h = all[`${method} ${path}`]
    if (!h) return new Response(JSON.stringify({ data: null, error: { code: 'NOT_MOCKED', message: `${method} ${url}` } }), { status: 404 })
    const r = await h(call)
    if (r instanceof Response) return r
    if (r.response) return r.response
    return new Response(JSON.stringify(r.body ?? { data: null, error: null }), {
      status: r.status ?? 200,
      headers: { 'Content-Type': 'application/json', ...(r.headers ?? {}) },
    })
  })
}

export function callsTo(method: string, path: string) {
  return calls.filter((c) => c.method === method && c.path === path)
}

/** SSE 응답 — 줄 끝을 \r\n으로(sse-starlette처럼), ping 주석 포함, 조각을 일부러 잘라서 보낸다 */
export function sse(events: [string, unknown][], { split = 7 }: { split?: number } = {}) {
  const text = ': ping\r\n\r\n' + events.map(([e, d]) => `event: ${e}\r\ndata: ${JSON.stringify(d)}\r\n\r\n`).join('')
  const enc = new TextEncoder()
  const chunks: string[] = []
  for (let i = 0; i < text.length; i += split) chunks.push(text.slice(i, i + split))
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      for (const ch of chunks) c.enqueue(enc.encode(ch))
      c.close()
    },
  })
  return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
}

const initial: State = useStore.getState()

export function resetAll(over: Partial<State> = {}) {
  localStorage.clear()
  resetTr() // 발췌 번역(메모리)도 시험마다 비운다
  sessionStorage.clear()
  queryClient.clear()
  timing.jobPollMs = 5
  timing.sttPollMs = 5
  timing.answerRefetchMs = 60_000
  // 기본: 시작 화면(세그먼트)과 옵션 모듈 O1(조직 말 학습)의 조직 선택을 모두 마친 사용자.
  // O1 은 제품에서는 기능 스위치 뒤에 숨겨 두지만(ADR-016), 그 화면들의 테스트가 살아 있도록 여기서는 켠다.
  // 꺼진 기본 상태(용어 탭 = 서류 용어)는 tests/terms.test.tsx 가 확인한다.
  features.o1 = true
  useStore.setState({ ...initial, groups: GROUPS as never, onboarded: true, started: true, segment: 'A', o1: true, docLang: 'ko', docLevel: 'easy', screen: 'translate', ...over }, true)
}

export function loginAs(over: Partial<State> = {}) {
  useStore.setState({ tokens: { access: TOKENS.access_token, refresh: TOKENS.refresh_token }, ...over })
}

export function renderApp() {
  return render(<App />)
}
