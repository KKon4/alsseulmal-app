// 발췌 번역 — 원문과 번역을 함께 (유저테스트 R4, docs/usertest-1128/06-quote-translation-plan.md, ADR-019)
//  · 서버(POST /docs/translate)는 받은 발췌도 번역도 저장하지 않는다. 숫자·날짜·부정 표현이 원문과 같은 번역만 준다.
//  · 번역은 이 기기에만 둔다: 화면에 있는 동안은 메모리, 저장한 서류의 것은 발췌와 같은 곳(docCache).
//    서류를 지우거나 로그아웃하면 함께 지운다(resetTr).
//  · 같은 순간에 부탁한 발췌는 한 번에(12개씩) 보낸다. 늘 끝 상태(통과·숨김·못 받음)로 간다 — '번역하는 중'에 멈추지 않는다.
import { useEffect } from 'react'
import { create } from 'zustand'
import { api, ApiFail, type DocLang, type TrLang } from '../api/client'
import { cachedTrs, rememberTr, type TrQ } from './docCache'

/** 번역이 없는 까닭 — mismatch: 원문과 숫자·날짜·부정이 달라 숨김 · off: AI를 쓸 수 없음 · failed: 받지 못함 · busy: 요청이 많음 · long: 너무 긴 발췌 */
export type TrWhy = 'mismatch' | 'off' | 'failed' | 'busy' | 'long'
export type Tr = { s: 'loading' } | ({ s: 'ok' } & TrQ) | { s: 'no'; why: TrWhy }
/** 번역을 함께 보여 줄 발췌의 출처 — 저장한 서류면 번역도 그 서류 곁에 남긴다 */
export type TrSrc = { docId?: number | null; docType?: string | null }

export const TR_MAX_QUOTE = 2000 // 서버의 발췌 한 개 상한과 같다
const CHUNK = 12
const WAIT_MS = 60_000 // 서버의 LLM 시간 상한(45초)보다 조금 길게

export const useTrStore = create<{ m: Record<string, Tr> }>(() => ({ m: {} }))
export const trKey = (lang: string, q: string) => lang + '\u0001' + q

type Job = { lang: TrLang; q: string; src: TrSrc }
let queue: Job[] = []
let timer: ReturnType<typeof setTimeout> | null = null
let gen = 0 // 로그아웃·서류 삭제 뒤에 도착한 응답은 버린다
const saved = new Map<string, Map<string, TrQ>>() // 언어별로 이 기기에 남겨 둔 번역 (언어마다 한 번만 읽는다)

function savedFor(lang: string): Map<string, TrQ> {
  let m = saved.get(lang)
  if (!m) {
    m = cachedTrs(lang)
    saved.set(lang, m)
  }
  return m
}

function put(entries: [string, Tr][]) {
  if (!entries.length) return
  useTrStore.setState((st) => {
    const m = { ...st.m }
    for (const [k, v] of entries) m[k] = v
    return { m }
  })
}

/** 지금 보여 줄 번역 상태 — 메모리 → 이 기기에 남긴 것 (없으면 undefined) */
export function trOf(lang: string, quote: string): Tr | undefined {
  const q = quote.trim()
  const mem = useTrStore.getState().m[trKey(lang, q)]
  if (mem) return mem
  const c = savedFor(lang).get(q)
  return c ? { s: 'ok', ...c } : undefined
}

/** 번역을 부탁한다 — 이미 있거나 받는 중이면 건너뛴다. retry 면 못 받은 것(failed·busy)을 다시 */
export function requestTr(lang: DocLang, quotes: (string | null | undefined)[], src: TrSrc = {}, retry = false) {
  if (lang === 'ko') return
  const st = useTrStore.getState().m
  const add: [string, Tr][] = []
  for (const raw of quotes) {
    const q = (raw ?? '').trim()
    if (!q) continue
    const k = trKey(lang, q)
    const cur = st[k] ?? add.find((x) => x[0] === k)?.[1]
    if (cur && !(retry && cur.s === 'no' && (cur.why === 'failed' || cur.why === 'busy'))) continue
    if (!cur) {
      const c = savedFor(lang).get(q)
      if (c) {
        add.push([k, { s: 'ok', ...c }])
        continue
      }
    }
    if (q.length > TR_MAX_QUOTE) {
      add.push([k, { s: 'no', why: 'long' }])
      continue
    }
    if (queue.some((x) => x.lang === lang && x.q === q)) continue
    add.push([k, { s: 'loading' }])
    queue.push({ lang, q, src })
  }
  put(add)
  if (queue.length && !timer) timer = setTimeout(flush, 0)
}

function flush() {
  timer = null
  const batch = queue
  queue = []
  const groups = new Map<string, Job[]>() // 언어·서류 종류가 같은 것끼리
  for (const x of batch) {
    const g = `${x.lang}|${x.src.docType ?? ''}`
    groups.set(g, [...(groups.get(g) ?? []), x])
  }
  for (const list of groups.values()) for (let i = 0; i < list.length; i += CHUNK) void send(list.slice(i, i + CHUNK))
}

async function send(items: Job[]) {
  const my = gen
  const lang = items[0].lang
  const ctrl = new AbortController()
  const t = setTimeout(() => ctrl.abort(), WAIT_MS)
  try {
    const out = await api.docTranslate({ lang, quotes: items.map((x) => x.q), doc_type: items[0].src.docType ?? null }, ctrl.signal)
    if (my !== gen) return
    put(
      items.map((x, i): [string, Tr] => {
        const it = out.items[i]
        const k = trKey(lang, x.q)
        if (it?.ok && it.text) {
          const tr: TrQ = { t: it.text, hl: it.hl ?? [] }
          if (x.src.docId) rememberTr(x.src.docId, lang, x.q, tr)
          return [k, { s: 'ok', ...tr }]
        }
        return [k, { s: 'no', why: it?.reason === 'mismatch' ? 'mismatch' : it?.reason === 'off' ? 'off' : 'failed' }]
      }),
    )
  } catch (e) {
    if (my !== gen) return
    const why: TrWhy = e instanceof ApiFail && e.status === 429 ? 'busy' : 'failed'
    put(items.map((x): [string, Tr] => [trKey(lang, x.q), { s: 'no', why }]))
  } finally {
    clearTimeout(t)
  }
}

/** 로그아웃·서류 삭제: 메모리의 번역과 받는 중인 요청을 모두 버린다 (기기에 남긴 것은 docCache 가 지운다) */
export function resetTr() {
  gen++
  queue = []
  if (timer) clearTimeout(timer)
  timer = null
  saved.clear()
  useTrStore.setState({ m: {} })
}

/**
 * 발췌 하나의 번역 상태. src 가 없거나 설명 언어가 한국어면 null(번역 자리를 그리지 않는다).
 * 처음 보이면 부탁하고, 받을 때까지는 'loading'.
 */
export function useQuoteTr(lang: DocLang, quote: string, src: TrSrc | undefined): Tr | null {
  const q = quote.trim()
  const on = !!src && lang !== 'ko' && !!q
  const mem = useTrStore((st) => st.m[trKey(lang, q)])
  const docId = src?.docId ?? null
  const docType = src?.docType ?? null
  useEffect(() => {
    if (on) requestTr(lang, [q], { docId, docType })
  }, [on, lang, q, docId, docType])
  if (!on) return null
  return mem ?? trOf(lang, q) ?? { s: 'loading' }
}
