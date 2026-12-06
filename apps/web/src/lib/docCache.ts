// 발췌(원문 문장) 기기 보관 — 원문 미저장 원칙 (ADR-015, 02-design-plan 3.2)
// 서버는 원문 저장을 켠 사용자의 것만 발췌를 저장한다. 그 밖에는 서류를 넣은 이 기기에만 문서 id별로 남겨,
// 나중에 기한 카드·점검 결과를 다시 열어도 '이 날짜가 어디서 왔는지'를 원문 한 줄로 보여 준다. 문서 전문은 남기지 않는다.
// 발췌의 번역(유저테스트 R4, ADR-019)도 원문에서 나온 글이라 같은 곳에 둔다 — 서버는 번역을 저장하지 않는다.
import type { DeadlineOut, DocOut } from '../api/client'
import { load, remove, save } from './storage'

const KEY = 'alss-doc-quotes'
const MAX_DOCS = 30
const MAX_TR = 80 // 한 서류·한 언어에 남기는 번역 수 (발췌 수만큼이면 충분하다)
type Q = { q: string; hl: unknown[][] }
export type TrQ = { t: string; hl: unknown[][] }
type Entry = { at: number; f: Record<string, Q>; d: Record<string, Q>; t?: Record<string, Q>; tr?: Record<string, Record<string, TrQ>> }
type Cache = Record<string, Entry>

const read = () => load<Cache>(KEY, {})

/** 분석 응답(발췌 포함)을 받았을 때 호출 — 저장한 문서(id 있음)만. 이미 받아 둔 번역은 그대로 둔다 */
export function rememberQuotes(doc: DocOut) {
  if (!doc.id) return
  const cache = read()
  const entry: Entry = { at: Date.now(), f: {}, d: {}, t: {}, tr: cache[String(doc.id)]?.tr }
  for (const f of doc.findings) if (f.quote) entry.f[f.code] = { q: f.quote, hl: f.hl ?? [] }
  for (const d of doc.deadlines) if (d.quote) entry.d[d.code] = { q: d.quote, hl: d.hl ?? [] }
  // 용어가 처음 나온 문장 (ADR-016) — 용어 탭이 '내 서류에서는' 으로 보여 준다
  for (const t of doc.terms ?? []) if (t.quote) entry.t![t.code] = { q: t.quote, hl: t.hl ?? [] }
  cache[String(doc.id)] = entry
  const ids = Object.keys(cache).sort((a, b) => cache[b].at - cache[a].at)
  for (const old of ids.slice(MAX_DOCS)) delete cache[old]
  save(KEY, cache)
}

/** 서버가 발췌 없이 준 문서에 이 기기의 발췌를 채운다 */
export function mergeQuotes(doc: DocOut): DocOut {
  const e = doc.id ? read()[String(doc.id)] : undefined
  if (!e) return doc
  return {
    ...doc,
    findings: doc.findings.map((f) => (f.quote || !e.f[f.code] ? f : { ...f, quote: e.f[f.code].q, hl: e.f[f.code].hl })),
    deadlines: mergeDeadlineQuotes(doc.deadlines),
    terms: (doc.terms ?? []).map((t) => (t.quote || !e.t?.[t.code] ? t : { ...t, quote: e.t[t.code].q, hl: e.t[t.code].hl })),
  }
}

/** 이 기기에 남아 있는, 그 서류에서 그 용어가 처음 나온 문장 (없으면 null) */
export function termQuote(docId: number, code: string): { quote: string; hl: unknown[][] } | null {
  const q = read()[String(docId)]?.t?.[code]
  return q ? { quote: q.q, hl: q.hl } : null
}

export function mergeDeadlineQuotes(list: DeadlineOut[]): DeadlineOut[] {
  const cache = read()
  return list.map((d) => {
    const e = d.document_id ? cache[String(d.document_id)]?.d[d.code] : undefined
    return d.quote || !e ? d : { ...d, quote: e.q, hl: e.hl }
  })
}

/** 저장한 서류의 발췌 번역을 이 기기에 남긴다 (검증을 통과한 것만 온다) */
export function rememberTr(docId: number, lang: string, quote: string, tr: TrQ) {
  const cache = read()
  const e: Entry = cache[String(docId)] ?? { at: Date.now(), f: {}, d: {}, t: {} }
  const byLang = (e.tr ??= {})
  const m = (byLang[lang] ??= {})
  delete m[quote] // 새로 넣은 것을 맨 뒤로 (오래된 것부터 지운다)
  m[quote] = tr
  const keys = Object.keys(m)
  for (const k of keys.slice(0, Math.max(0, keys.length - MAX_TR))) delete m[k]
  cache[String(docId)] = e
  save(KEY, cache)
}

/** 이 기기에 남겨 둔 번역 전부 (한 언어) — 발췌 글자를 열쇠로 */
export function cachedTrs(lang: string): Map<string, TrQ> {
  const out = new Map<string, TrQ>()
  for (const e of Object.values(read())) for (const [q, tr] of Object.entries(e.tr?.[lang] ?? {})) out.set(q, tr)
  return out
}

export function forgetQuotes(docId: number) {
  const cache = read()
  delete cache[String(docId)]
  save(KEY, cache)
}

/** 로그아웃하면 지운다 (여럿이 쓰는 기기에 남의 서류 문장이 남지 않게) — 번역도 함께 */
export const clearQuotes = () => remove(KEY)
