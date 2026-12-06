// '서명·납부 전 체크'에 누른 표시 — 이 기기에만 둔다 (서버에 보내지 않는다 · API 계약을 바꾸지 않는다).
// 저장한 서류(id 있음)는 다시 열어도 남고, 체험(저장 안 됨)은 화면을 떠나면 사라진다.
import { load, remove, save } from './storage'

const KEY = 'alss-doc-checks'
const MAX_DOCS = 30
type Cache = Record<string, { at: number; on: number[] }>

export function loadChecks(docId: number | null | undefined): number[] {
  if (!docId) return []
  return load<Cache>(KEY, {})[String(docId)]?.on ?? []
}

export function saveChecks(docId: number | null | undefined, on: number[]) {
  if (!docId) return
  const cache = load<Cache>(KEY, {})
  if (on.length) cache[String(docId)] = { at: Date.now(), on }
  else delete cache[String(docId)]
  const ids = Object.keys(cache).sort((a, b) => cache[b].at - cache[a].at)
  for (const old of ids.slice(MAX_DOCS)) delete cache[old]
  save(KEY, cache)
}

export function forgetChecks(docId: number) {
  const cache = load<Cache>(KEY, {})
  delete cache[String(docId)]
  save(KEY, cache)
}

/** 로그아웃하면 지운다 */
export const clearChecks = () => remove(KEY)
