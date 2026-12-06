// 서류 용어 찾기 (ADR-016) — 서버의 app/docs/glossary.py search() 와 같은 순서: 표제어 → 다른 이름 → 영어 이름 → 뜻풀이.
// 사전에 없는 말은 빈 목록을 돌려준다 (뜻을 지어내지 않는다).
import type { GlossaryTermOut } from '../api/client'

const squash = (s: string) => s.replace(/\s+/g, '').toLowerCase()

export function searchTerms(terms: GlossaryTermOut[], query: string, limit = 20): GlossaryTermOut[] {
  const q = squash(query)
  if (!q) return []
  const ranked: { rank: number; i: number; t: GlossaryTermOut }[] = []
  terms.forEach((t, i) => {
    const name = squash(t.term)
    const names = [name, ...t.aliases.map(squash)]
    let rank: number
    if (name === q) rank = 0
    else if (names.includes(q)) rank = 1
    else if (name.startsWith(q)) rank = 2
    else if (names.some((n) => n.includes(q))) rank = 3
    else if (t.name !== t.term && squash(t.name).includes(q)) rank = 4
    else if (squash(t.easy + t.detail).includes(q)) rank = 5
    else return
    ranked.push({ rank, i, t })
  })
  return ranked
    .sort((a, b) => a.rank - b.rank || a.i - b.i)
    .slice(0, limit)
    .map((r) => r.t)
}

export type Place = { text: string; hl: [number, number, string][] }

/** 지금 화면에 있는 서류의 원문에서 글자 그대로 찾는다 — 그 말이 든 줄과 줄 안의 자리 (사전에 없는 말도 서류에 있으면 보여 준다) */
export function findInText(query: string, text: string, max = 8): { places: Place[]; total: number } {
  const q = query.trim()
  const places: Place[] = []
  let total = 0
  if (q.length < 2 || !text) return { places, total }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (!line) continue
    const hl: [number, number, string][] = []
    let from = 0
    for (;;) {
      const at = line.indexOf(q, from)
      if (at < 0) break
      hl.push([at, at + q.length, 'term'])
      from = at + q.length
    }
    if (!hl.length) continue
    total += 1
    if (places.length < max) places.push({ text: line, hl })
  }
  return { places, total }
}

/** 가나다 순 */
export const byName = (a: GlossaryTermOut, b: GlossaryTermOut) => a.name.localeCompare(b.name, 'ko')
