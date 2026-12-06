// 남은 기한 → 캘린더 파일(.ics). 이 기기에서 만든다 (유저테스트 2026-11-28, R6: 캘린더와 이어지면 좋겠다).
// 넣는 것: 기한의 이름 · 날짜 · 어디서 · 날짜가 어디서 왔는지. 서류의 원문·발췌는 넣지 않는다 (원문 미저장 원칙).
// 프로토타입(prototype/v3/docs.js)의 icsText 와 같은 모양이다.
import type { DeadlineOut } from '../api/client'
import { tx } from './i18n'

const z = (n: number) => (n < 10 ? '0' : '') + n
const day = (iso: string, plus = 0) => {
  const [y, m, d] = iso.split('-').map(Number)
  const t = new Date(Date.UTC(y, m - 1, d + plus))
  return `${t.getUTCFullYear()}${z(t.getUTCMonth() + 1)}${z(t.getUTCDate())}`
}
const esc = (v: string) =>
  v
    .replace(/\\/g, '\\\\')
    .replace(/[,;]/g, (c) => '\\' + c)
    .replace(/\r?\n/g, '\\n')
/** 한 줄이 길면 접는다 (RFC 5545 — 이어지는 줄은 빈칸으로 시작) */
const fold = (line: string) => {
  const out: string[] = []
  let rest = line
  while (rest.length > 60) {
    out.push(rest.slice(0, 60))
    rest = ' ' + rest.slice(60)
  }
  out.push(rest)
  return out.join('\r\n')
}

export function icsText(list: DeadlineOut[], now = new Date()): string {
  const stamp = `${now.getUTCFullYear()}${z(now.getUTCMonth() + 1)}${z(now.getUTCDate())}T${z(now.getUTCHours())}${z(now.getUTCMinutes())}${z(now.getUTCSeconds())}Z`
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//alsseulmal//deadlines//KO', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH']
  for (const d of list) {
    const src = tx(d.provenance === 'sourced' ? '원문에 적힌 날짜' : d.provenance === 'user' ? '내가 고친 날짜' : '계산한 날짜 — 원문·기관에서 확인 필요')
    const title = tx(d.title)
    lines.push(
      'BEGIN:VEVENT',
      `UID:alsseulmal-${d.id ?? d.code}-${d.due_date}@alsseulmal`,
      'DTSTAMP:' + stamp,
      'DTSTART;VALUE=DATE:' + day(d.due_date),
      'DTEND;VALUE=DATE:' + day(d.due_date, 1),
      fold('SUMMARY:' + esc(title + (d.doc_title ? ` (${tx(d.doc_title)})` : ''))),
      fold('DESCRIPTION:' + esc([d.place ? tx(d.place) : '', src, tx('알쓸말에서 내보냄')].filter(Boolean).join(' · '))),
      'BEGIN:VALARM',
      'ACTION:DISPLAY',
      fold('DESCRIPTION:' + esc(title)),
      'TRIGGER:-PT15H', // 하루 전 09:00
      'END:VALARM',
      'END:VEVENT',
    )
  }
  lines.push('END:VCALENDAR')
  return lines.join('\r\n') + '\r\n'
}

/** 파일로 내려받는다. 내보낸 건수를 돌려준다 (0 = 내보낼 것이 없다, -1 = 이 브라우저에서 못 한다) */
export function downloadIcs(list: DeadlineOut[]): number {
  if (!list.length) return 0
  try {
    const url = URL.createObjectURL(new Blob([icsText(list)], { type: 'text/calendar;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = 'alsseulmal-deadlines.ics'
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 4000)
    return list.length
  } catch {
    return -1
  }
}
