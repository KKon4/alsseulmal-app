// SSE 파서 + 번역 스트림 (명세 5장 SSE 규약). EventSource는 POST·헤더를 못 쓰므로 fetch + ReadableStream.
// 이벤트: meta {id, sources} → token {text}… → fields {meaning, mood, register, foreign, context_hint}
//        → done {confidence, gloss_regenerated, answered_by, phrase, error?} / error {code, message}
import { ApiFail, authedFetch, type ApiError, type TranslateResult } from './client'
import type { components } from './schema'

export type SseEvent = { event: string; data: string }

/**
 * 순수 파서: 텍스트 조각을 넣으면 완성된 이벤트를 돌려준다.
 * 줄 끝 \r\n · \n · \r 모두 허용, ':'로 시작하는 줄(ping 주석)은 무시, data 여러 줄은 \n으로 잇는다.
 */
export function createSseParser() {
  let buf = ''
  let event = ''
  let data: string[] = []
  const flush = (out: SseEvent[]) => {
    if (data.length) out.push({ event: event || 'message', data: data.join('\n') })
    event = ''
    data = []
  }
  const line = (l: string, out: SseEvent[]) => {
    if (l === '') return flush(out)
    if (l.startsWith(':')) return
    const i = l.indexOf(':')
    const field = i < 0 ? l : l.slice(0, i)
    let value = i < 0 ? '' : l.slice(i + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
    // id·retry는 쓰지 않는다
  }
  return {
    feed(chunk: string): SseEvent[] {
      const out: SseEvent[] = []
      buf += chunk
      for (;;) {
        const m = /\r\n|\n|\r/.exec(buf)
        if (!m) break
        // 조각 끝이 \r 로 끝나면 다음 조각의 \n과 짝일 수 있어 기다린다
        if (m[0] === '\r' && m.index === buf.length - 1) break
        line(buf.slice(0, m.index), out)
        buf = buf.slice(m.index + m[0].length)
      }
      return out
    },
    end(): SseEvent[] {
      const out: SseEvent[] = []
      if (buf) line(buf, out)
      buf = ''
      flush(out)
      return out
    },
  }
}

// 이벤트 데이터 타입 — 생성 타입에서 골라 쓴다 (SSE 본문은 OpenAPI에 없음)
export type MetaEvent = Pick<TranslateResult, 'id'> & { sources: components['schemas']['SourceRef'][] }
export type TokenEvent = { text: string }
export type FieldsEvent = Pick<TranslateResult, 'meaning' | 'mood' | 'register' | 'context_hint'> & { foreign: Record<string, string> }
export type DoneEvent = Pick<TranslateResult, 'confidence' | 'gloss_regenerated' | 'answered_by' | 'phrase'> & { error?: ApiError | null }

export type StreamHandlers = {
  meta?: (d: MetaEvent) => void
  token?: (d: TokenEvent) => void
  fields?: (d: FieldsEvent) => void
  done?: (d: DoneEvent) => void
  error?: (d: ApiError) => void
  /** 서버가 SSE 대신 JSON 봉투를 돌려준 경우 (stream 미지원 등) */
  json?: (env: { data?: TranslateResult | null; error?: ApiError | null }) => void
}

function dispatch(ev: SseEvent, h: StreamHandlers) {
  let d: unknown
  try {
    d = JSON.parse(ev.data)
  } catch {
    return
  }
  switch (ev.event) {
    case 'meta':
      return h.meta?.(d as MetaEvent)
    case 'token':
      return h.token?.(d as TokenEvent)
    case 'fields':
      return h.fields?.(d as FieldsEvent)
    case 'done':
      return h.done?.(d as DoneEvent)
    case 'error':
      return h.error?.(d as ApiError)
  }
}

/** ReadableStream(또는 본문 전체)을 읽어 이벤트마다 handler를 부른다. 조각 사이가 idleMs 넘게 비면 끊는다. */
export async function readSse(res: Response, h: StreamHandlers, idleMs = 120_000, signal?: AbortSignal): Promise<void> {
  const parser = createSseParser()
  const body = res.body as ReadableStream<Uint8Array> | null
  if (!body || typeof body.getReader !== 'function') {
    const text = await res.text()
    for (const ev of [...parser.feed(text), ...parser.end()]) dispatch(ev, h)
    return
  }
  const reader = body.getReader()
  const dec = new TextDecoder()
  let idle: ReturnType<typeof setTimeout> | null = null
  let timedOut = false
  const arm = () => {
    if (idle) clearTimeout(idle)
    idle = setTimeout(() => {
      timedOut = true
      reader.cancel().catch(() => undefined)
    }, idleMs)
  }
  const onAbort = () => reader.cancel().catch(() => undefined)
  signal?.addEventListener('abort', onAbort)
  try {
    arm()
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      arm()
      const chunk = typeof value === 'string' ? value : dec.decode(value, { stream: true })
      for (const ev of parser.feed(chunk)) dispatch(ev, h)
    }
    for (const ev of [...parser.feed(dec.decode()), ...parser.end()]) dispatch(ev, h)
  } finally {
    if (idle) clearTimeout(idle)
    signal?.removeEventListener('abort', onAbort)
  }
  if (timedOut) throw new ApiFail(0, { code: 'CLIENT_TIMEOUT', message: '응답이 너무 늦어요. 잠시 후 다시 시도해 주세요' })
  if (signal?.aborted) throw new ApiFail(0, { code: 'ABORTED', message: '취소했어요' })
}

/** POST /api/translate (stream:true). 401→refresh, TRIAL_EXHAUSTED·429 같은 JSON 오류는 ApiFail로 던진다. */
export async function translateStream(
  body: components['schemas']['TranslateIn2'],
  h: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const res = await authedFetch('/api/translate', 'POST', { body: { ...body, stream: true }, trial: true, signal, accept: 'text/event-stream' })
  const ct = res.headers.get('Content-Type') ?? ''
  if (!ct.includes('text/event-stream')) {
    // 서버가 SSE 대신 봉투를 준 경우
    const env = (await res.json()) as { data?: TranslateResult | null; error?: ApiError | null }
    h.json?.(env)
    return
  }
  await readSse(res, h, 120_000, signal)
}
