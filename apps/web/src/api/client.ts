// 타입 있는 fetch 클라이언트 — 모든 요청·응답 타입은 openapi-typescript 생성물(schema.d.ts)에서 꺼낸다 (명세 5장).
// 인증: Authorization: Bearer <access>. 401이면 /api/auth/refresh 한 번(동시 요청은 하나로 묶음) → 재시도 → 실패면 로그아웃.
// 비회원: Authorization 없이 X-Trial-Token(기기 UUID) — 서버는 번역만 3회 허용.
import type { components, paths } from './schema'

export type Schemas = components['schemas']
export type ApiError = Schemas['ApiError']
/** 오류 응답 (400/401/403/404/409/413/422/429/501) */
export type ErrorEnvelope = Schemas['ErrorEnvelope']
export type NotifySettings = Schemas['NotifySettings']
export type NotifyPatch = Schemas['NotifyPatch']
export type Group = Schemas['GroupOut']
export type TranslateResult = Schemas['TranslateResult']
export type SourceRef = Schemas['SourceRef']
export type ContextResult = Schemas['ContextResult']
export type ContextChips = Schemas['ContextChips']
export type Card = Schemas['CardOut']
export type TodayOut = Schemas['TodayOut']
export type Term = Schemas['TermOut']
export type TermDetail = Schemas['TermDetail']
export type MeOut = Schemas['MeOut']
export type GroupPick = Schemas['GroupPick']
export type Tokens = Schemas['Tokens']
export type AuthOut = Schemas['AuthOut']
export type JobOut = Schemas['JobOut']
export type QuestionOut = Schemas['QuestionOut']
export type QuestionListItem = Schemas['QuestionListItem']
export type AnswerOut = Schemas['AnswerOut']
export type NotificationOut = Schemas['NotificationOut']
export type QuizOut = Schemas['QuizOut']
export type QuizResult = Schemas['QuizResult']
export type CandidateOut = Schemas['CandidateOut']
export type LevelOut = Schemas['LevelOut']
export type LookupOut = Schemas['LookupOut']
export type LookupSense = Schemas['LookupSenseOut']
export type LookupSaveOut = Schemas['LookupSaveOut']
// 학습 홈·코스·세션 (ADR-012)
export type LearnHome = Schemas['LearnHome']
export type CourseOut = Schemas['CourseOut']
export type CourseDetail = Schemas['CourseDetail']
export type WordOfDay = Schemas['WordOfDay']
export type SessionIn = Schemas['SessionIn']
/** 세션 요청 (size는 서버 기본 8) */
export type SessionReq = { mode: SessionIn['mode']; course?: string | null; size?: number }
export type SessionOut = Schemas['SessionOut']
export type CardContext = Schemas['CardContext']
export type UsedOut = Schemas['UsedOut']
// 문서 읽기 (11주차 피벗, ADR-015 · 부록 v1.5)
export type DocOut = Schemas['DocOut']
export type DocAnalyzeIn = Schemas['DocAnalyzeIn']
export type DocListItem = Schemas['DocListItem']
export type DocSample = Schemas['DocSampleOut']
export type DocGuide = Schemas['DocGuideOut']
export type FindingOut = Schemas['FindingOut']
export type DeadlineOut = Schemas['DeadlineOut']
export type DeadlineHome = Schemas['DeadlineHome']
export type DeadlinePatch = Schemas['DeadlinePatch']
export type SeasonOut = Schemas['SeasonOut']
export type ExtractOut = Schemas['ExtractOut']
export type DocQaOut = Schemas['DocQaOut']
export type DocTermOut = Schemas['DocTermOut']
export type GlossaryOut = Schemas['GlossaryOut']
export type GlossaryTermOut = Schemas['GlossaryTermOut']
export type DocTermsOut = Schemas['DocTermsOut']
export type DocTranslateOut = Schemas['DocTranslateOut']
export type QuoteTrOut = Schemas['QuoteTrOut']
export type TrLang = Schemas['DocTranslateIn']['lang']
export type DocLang = NonNullable<DocAnalyzeIn['lang']>
export type DocLevel = NonNullable<DocAnalyzeIn['level']>
export type DocSource = NonNullable<DocAnalyzeIn['source']>
export type Segment = '' | 'A' | 'B'

// ---------- paths → 요청/응답 타입 ----------
type Method = 'get' | 'post' | 'put' | 'patch' | 'delete'
type Op<P extends keyof paths, M extends Method> = NonNullable<paths[P][M]>
type JsonOf<R> = R extends { content: { 'application/json': infer J } } ? J : never
type SuccessOf<O> = O extends { responses: infer R } ? JsonOf<R[Extract<keyof R, 200 | 201 | 202>]> : never
type BodyOf<O> = O extends { requestBody: { content: { 'application/json': infer B } } }
  ? B
  : O extends { requestBody?: { content: { 'application/json': infer B } } }
    ? B
    : never
type QueryOf<O> = O extends { parameters: { query?: infer Q } } ? Q : never
type PathParamsOf<O> = O extends { parameters: { path: infer X } } ? X : never

/** 봉투 { data, error } — 성공이어도 error가 같이 올 수 있다 (LLM 지연 → 사전 결과 + 안내) */
export type Envelope<P extends keyof paths, M extends Method> = SuccessOf<Op<P, M>>
export type DataOf<P extends keyof paths, M extends Method> = NonNullable<Envelope<P, M>['data']>

export class ApiFail extends Error {
  status: number
  error: ApiError
  retryAfter: number | null
  constructor(status: number, error: ApiError, retryAfter: number | null = null) {
    super(error.message)
    this.status = status
    this.error = error
    this.retryAfter = retryAfter
  }
  get code() {
    return this.error.code
  }
}

/** 메시지 + 힌트 ('… · 마이페이지에서 인증 퀴즈를 풀어 주세요') */
export function errFull(e: unknown): string {
  const m = errMessage(e)
  return e instanceof ApiFail && e.error.hint ? `${m} · ${e.error.hint}` : m
}

export function errMessage(e: unknown): string {
  if (e instanceof ApiFail) {
    if (e.code === 'RATE_LIMITED' && e.retryAfter) return `${e.error.message} (${e.retryAfter}초 뒤 다시 시도)`
    return e.error.message
  }
  return '알 수 없는 오류가 났어요'
}

// ---------- 세션 연결 (스토어가 주입) ----------
type SessionHooks = {
  access: () => string | null
  refresh: () => string | null
  trial: () => string
  setTokens: (t: Tokens) => void
  loggedOut: () => void
}
let hooks: SessionHooks = { access: () => null, refresh: () => null, trial: () => '', setTokens: () => {}, loggedOut: () => {} }
export function configureClient(h: SessionHooks) {
  hooks = h
}

// CPU 로컬 LLM은 한 번에 수십 초가 걸릴 수 있어 넉넉히
export const TIMEOUT_MS = 150_000

function authHeaders(headers: Headers, trial: boolean) {
  const access = hooks.access()
  // 로그아웃 상태에선 Authorization을 아예 보내지 않는다 (잘못된 Bearer는 체험 토큰이 있어도 401)
  if (access) headers.set('Authorization', `Bearer ${access}`)
  else if (trial && hooks.trial()) headers.set('X-Trial-Token', hooks.trial())
}

let refreshing: Promise<boolean> | null = null
/** refresh 토큰으로 access를 새로 받는다. 동시에 여러 요청이 401을 받아도 refresh는 한 번만. */
export function refreshOnce(): Promise<boolean> {
  if (refreshing) return refreshing
  const rt = hooks.refresh()
  if (!rt) return Promise.resolve(false)
  refreshing = (async () => {
    try {
      const r = await fetch('/api/auth/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: rt }),
      })
      if (!r.ok) return false
      const body = (await r.json()) as { data?: Tokens | null }
      if (!body.data?.access_token) return false
      hooks.setTokens(body.data)
      return true
    } catch {
      return false
    } finally {
      setTimeout(() => (refreshing = null), 0)
    }
  })()
  return refreshing
}

async function readError(r: Response): Promise<ApiFail> {
  const ra = Number(r.headers.get('Retry-After'))
  const retryAfter = Number.isFinite(ra) && ra > 0 ? ra : null
  let body: unknown = null
  try {
    body = await r.json()
  } catch {
    /* 본문 없음 */
  }
  const b = body as Partial<ErrorEnvelope> | null
  if (b?.error?.code) return new ApiFail(r.status, b.error, retryAfter)
  // 봉투가 아닌 응답(프록시 오류 등) 대비
  if (r.status === 422) return new ApiFail(r.status, { code: 'VALIDATION_ERROR', message: '입력값을 확인해 주세요' }, retryAfter)
  return new ApiFail(r.status, { code: 'HTTP_' + r.status, message: '요청이 실패했어요' }, retryAfter)
}

function networkFail(e: unknown): ApiFail {
  if (e instanceof ApiFail) return e
  const aborted = (e as Error)?.name === 'AbortError'
  return new ApiFail(0, {
    code: aborted ? 'CLIENT_TIMEOUT' : 'NETWORK',
    message: aborted ? '응답이 너무 늦어요. 잠시 후 다시 시도해 주세요' : '서버에 연결할 수 없어요',
  })
}

export type FetchOpts = {
  body?: unknown
  form?: FormData
  trial?: boolean // 비회원 체험 토큰을 붙인다 (번역만)
  signal?: AbortSignal
  timeoutMs?: number
  accept?: string
}

/**
 * 인증 헤더·401 refresh·재시도까지 처리한 Response (본문은 아직 안 읽음).
 * !ok면 ApiFail을 던진다. SSE처럼 본문을 직접 읽어야 하는 곳에서 쓴다.
 */
export async function authedFetch(path: string, method: string, opts: FetchOpts = {}): Promise<Response> {
  const isAuthPath = path.startsWith('/api/auth/')
  const send = async () => {
    const headers = new Headers()
    authHeaders(headers, !!opts.trial)
    if (opts.accept) headers.set('Accept', opts.accept)
    let body: BodyInit | undefined
    if (opts.form) body = opts.form
    else if (opts.body !== undefined) {
      headers.set('Content-Type', 'application/json')
      body = JSON.stringify(opts.body)
    }
    const ctrl = new AbortController()
    const timer = opts.timeoutMs ? setTimeout(() => ctrl.abort(), opts.timeoutMs) : null
    const onAbort = () => ctrl.abort()
    opts.signal?.addEventListener('abort', onAbort)
    try {
      return await fetch(path, { method, headers, body, signal: ctrl.signal })
    } finally {
      if (timer) clearTimeout(timer)
      opts.signal?.removeEventListener('abort', onAbort)
    }
  }
  try {
    const sentWith = hooks.access()
    let r = await send()
    if (r.status === 401 && !isAuthPath && sentWith) {
      // 다른 요청이 이미 새 토큰을 받았으면 refresh 없이 재시도
      if (hooks.access() && hooks.access() !== sentWith) r = await send()
      else if (await refreshOnce()) r = await send()
      else {
        hooks.loggedOut()
        throw new ApiFail(401, { code: 'UNAUTHORIZED', message: '다시 로그인해 주세요' })
      }
      if (r.status === 401) {
        hooks.loggedOut()
        throw new ApiFail(401, { code: 'UNAUTHORIZED', message: '다시 로그인해 주세요' })
      }
    }
    if (!r.ok) throw await readError(r)
    return r
  } catch (e) {
    throw networkFail(e)
  }
}

function buildPath(path: string, params?: Record<string, string | number>, query?: Record<string, unknown>): string {
  let p = path.replace(/\{(\w+)\}/g, (_, k: string) => encodeURIComponent(String(params?.[k] ?? '')))
  if (query) {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(query)) {
      if (v === undefined || v === null || v === '') continue
      if (Array.isArray(v)) for (const x of v) qs.append(k, String(x)) // ?my=a&my=b
      else qs.set(k, String(v))
    }
    const s = qs.toString()
    if (s) p += '?' + s
  }
  return p
}

type CallOpts<O> = {
  params?: PathParamsOf<O>
  query?: QueryOf<O>
  body?: BodyOf<O>
  form?: FormData
  trial?: boolean
  signal?: AbortSignal
}

/** 경로·메서드로 요청/응답 타입이 정해지는 호출. 봉투를 그대로 돌려준다 (data + error 안내). */
export async function call<P extends keyof paths, M extends Method>(
  method: M,
  path: P,
  opts: CallOpts<Op<P, M>> = {},
): Promise<Envelope<P, M>> {
  const url = buildPath(path as string, opts.params as Record<string, string | number>, opts.query as Record<string, unknown>)
  const r = await authedFetch(url, method.toUpperCase(), {
    body: opts.body,
    form: opts.form,
    trial: opts.trial,
    signal: opts.signal,
    timeoutMs: TIMEOUT_MS,
  })
  try {
    return (await r.json()) as Envelope<P, M>
  } catch {
    throw new ApiFail(r.status, { code: 'NETWORK', message: '서버 응답을 읽지 못했어요' })
  }
}

/** data만 필요할 때 (data가 없으면 error로 실패 처리) */
export async function callData<P extends keyof paths, M extends Method>(
  method: M,
  path: P,
  opts: CallOpts<Op<P, M>> = {},
): Promise<DataOf<P, M>> {
  const env = (await call(method, path, opts)) as { data?: unknown; error?: ApiError | null }
  if (env.data === undefined || env.data === null) {
    throw new ApiFail(200, env.error ?? { code: 'EMPTY', message: '응답이 비었어요' })
  }
  return env.data as DataOf<P, M>
}

// ---------- 엔드포인트 (명세 5장) ----------
export type OAuthProvider = 'kakao' | 'google'
/** 소셜 로그인 콜백 주소 (인가 요청과 교환에 같은 값을 써야 한다) */
export function oauthRedirect(provider: OAuthProvider): string {
  return `${window.location.origin}/oauth/${provider}`
}
type B<P extends keyof paths, M extends Method> = BodyOf<Op<P, M>>

export const api = {
  // 인증
  // X-Trial-Token을 같이 보내면 서버가 이 기기의 체험 번역을 새 계정으로 옮긴다 (로그인 직후 그 결과 저장 가능)
  signup: (body: B<'/api/auth/signup', 'post'>, opts: { trial?: boolean } = {}) =>
    callData('post', '/api/auth/signup', { body, trial: opts.trial ?? true }),
  login: (body: B<'/api/auth/login', 'post'>, opts: { trial?: boolean } = {}) =>
    callData('post', '/api/auth/login', { body, trial: opts.trial ?? true }),
  logout: () => call('post', '/api/auth/logout'),
  verify: (token: string) => callData('post', '/api/auth/verify', { body: { token } }),
  resendVerify: () => callData('post', '/api/auth/verify/resend'),
  forgot: (email: string) => callData('post', '/api/auth/password/forgot', { body: { email } }),
  reset: (token: string, password: string) => callData('post', '/api/auth/password/reset', { body: { token, password } }),
  // 소셜 로그인: 인가 URL 받기 → 공급사 로그인 → /oauth/{p}?code&state 로 돌아와 교환 (state는 서버가 서명·검증)
  oauthUrl: (provider: OAuthProvider, redirect_uri: string) =>
    callData('get', '/api/auth/oauth/{provider}/url', { params: { provider }, query: { redirect_uri } }),
  oauthLogin: (provider: OAuthProvider, body: B<'/api/auth/oauth/{provider}', 'post'>) =>
    callData('post', '/api/auth/oauth/{provider}', { params: { provider }, body, trial: true }),
  // 내 정보
  me: () => callData('get', '/api/me'),
  putGroups: (body: B<'/api/me/groups', 'put'>) => callData('put', '/api/me/groups', { body }),
  patchSettings: (body: B<'/api/me/settings', 'patch'>) => callData('patch', '/api/me/settings', { body }),
  quiz: (group: string) => callData('get', '/api/me/quiz', { query: { group } }),
  submitQuiz: (body: B<'/api/me/quiz', 'post'>) => callData('post', '/api/me/quiz', { body }),
  notifications: () => callData('get', '/api/notifications'),
  readNotification: (nid: number) => call('post', '/api/notifications/{nid}/read', { params: { nid } }),
  // 번역·해설
  groups: () => callData('get', '/api/groups'),
  translate: (body: B<'/api/translate', 'post'>, signal?: AbortSignal) =>
    call('post', '/api/translate', { body, trial: true, signal }),
  getTranslation: (tid: string) => callData('get', '/api/translate/{tid}', { params: { tid } }),
  save: (tid: string) => callData('post', '/api/translate/{tid}/save', { params: { tid } }),
  context: (body: B<'/api/context', 'post'>) => call('post', '/api/context', { body }),
  sttUpload: (file: File, lang = 'ko') => {
    const form = new FormData()
    form.append('audio', file)
    form.append('lang', lang) // 전사 언어 — 다국어 음성 입력 (ADR-015)
    return callData('post', '/api/stt/upload', { form })
  },
  // 문서 읽기 (ADR-015): 서류 넣기(R1) → 점검(R2) → 기한(R3). 점검·글자 인식·질문은 비회원도(체험 토큰), 목록·기한은 회원만
  docSamples: () => callData('get', '/api/docs/samples', { trial: true }),
  // 문서 유형마다 '서명 전에 볼 것' + 점검 규칙 수 — 서류를 넣기 전에도 본다 (유저테스트 2026-11-28)
  docTypes: () => callData('get', '/api/docs/types', { trial: true }),
  docExtract: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return callData('post', '/api/docs/extract', { form, trial: true })
  },
  docAnalyze: (body: DocAnalyzeIn, signal?: AbortSignal) => callData('post', '/api/docs/analyze', { body, trial: true, signal }),
  docQa: (body: B<'/api/docs/qa', 'post'>) => callData('post', '/api/docs/qa', { body, trial: true }),
  /** 발췌 번역 (유저테스트 R4, ADR-019) — 서버는 저장하지 않는다. 검증을 통과한 번역만 온다 */
  docTranslate: (body: B<'/api/docs/translate', 'post'>, signal?: AbortSignal) => callData('post', '/api/docs/translate', { body, trial: true, signal }),
  docs: () => callData('get', '/api/docs'),
  // 서류 용어 (ADR-016): 사전 전체(사람이 쓴 뜻풀이) · 내 서류마다 나온 용어(코드·횟수 — 문장은 기기에)
  docGlossary: (lang: DocLang = 'ko') => callData('get', '/api/docs/glossary', { query: { lang }, trial: true }),
  docTerms: () => callData('get', '/api/docs/terms'),
  doc: (doc_id: number) => callData('get', '/api/docs/{doc_id}', { params: { doc_id } }),
  deleteDoc: (doc_id: number) => callData('delete', '/api/docs/{doc_id}', { params: { doc_id } }),
  deadlines: () => callData('get', '/api/deadlines'),
  patchDeadline: (deadline_id: number, body: DeadlinePatch) =>
    callData('patch', '/api/deadlines/{deadline_id}', { params: { deadline_id }, body }),
  addSeason: (code: string) => callData('post', '/api/deadlines/season', { body: { code } }),
  // 계측 (MVP2): 이름과 개수·코드만 — 문서 내용은 보내지 않는다
  event: (name: string, props: Record<string, string | number | boolean | null> = {}) =>
    callData('post', '/api/events', { body: { name, props }, trial: true }),
  job: (job_id: number) => callData('get', '/api/jobs/{job_id}', { params: { job_id } }),
  // 학습
  today: () => callData('get', '/api/cards/today'),
  review: (card_id: number, correct: boolean) =>
    callData('post', '/api/cards/{card_id}/review', { params: { card_id }, body: { correct } }),
  // 학습 홈·코스·세션 (ADR-012): 적응 지수·주간 점·오늘의 말·코스, 세션(오늘/코스/복습/졸업 시험), 써 봤어요 미션
  learnHome: () => callData('get', '/api/learn/home'),
  learnSession: (body: SessionReq) => callData('post', '/api/learn/session', { body: { size: 8, ...body } as SessionIn }),
  learnCourse: (code: string) => callData('get', '/api/learn/course/{code}', { params: { code } }),
  learnUsed: (term_id: number) => callData('post', '/api/learn/used', { body: { term_id } }),
  // 찾기 (ADR-011): 단어 조회는 비회원도(체험 토큰), 카드 저장은 회원만
  lookup: (q: string, my: string[], bg: string[], safe = true) =>
    callData('get', '/api/lookup', { query: { q, my, bg, safe }, trial: true }),
  lookupSave: (body: B<'/api/lookup/save', 'post'>) => callData('post', '/api/lookup/save', { body }),
  // 사전
  dict: (q = '', group = '', safe = true) => callData('get', '/api/dict', { query: { q, group, safe } }),
  term: (term_id: number, safe = true) => callData('get', '/api/dict/{term_id}', { params: { term_id }, query: { safe } }),
  // 커뮤니티
  ask: (text: string, target_group_id: number) =>
    callData('post', '/api/community/questions', { body: { text, target_group_id, anonymous: true } }),
  questions: (scope: 'mine' | 'inbox' | 'open') => callData('get', '/api/community/questions', { query: { scope } }),
  question: (qid: number) => callData('get', '/api/community/questions/{qid}', { params: { qid } }),
  answer: (qid: number, text: string) =>
    callData('post', '/api/community/questions/{qid}/answers', { params: { qid }, body: { text } }),
  adopt: (aid: number) => callData('post', '/api/community/answers/{aid}/adopt', { params: { aid } }),
  report: (aid: number, reason: string) =>
    callData('post', '/api/community/answers/{aid}/report', { params: { aid }, body: { reason } }),
  // 검증 (관리)
  candidates: () => callData('get', '/api/admin/candidates'),
  vote: (sense_id: number, body: B<'/api/admin/candidates/{sense_id}/vote', 'post'>) =>
    callData('post', '/api/admin/candidates/{sense_id}/vote', { params: { sense_id }, body }),
}
