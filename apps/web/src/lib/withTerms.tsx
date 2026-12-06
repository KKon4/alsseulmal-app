// 글 안의 사전 용어를 누르는 글자로 그린다 — 발췌(Excerpt)와 원문 전체(DocView)가 같이 쓴다 (유저테스트 2026-11-28, R1·R11)
import type { ReactNode } from 'react'

/** 글 안의 용어 자리 [시작, 끝, 용어 코드] — 발췌(또는 원문) 안의 위치, 앞에서부터 */
export type TermSpan = [number, number, string]

/**
 * text 의 [from, to) 조각을 그리되, 그 안에 온전히 든 용어 자리는 누르는 글자로 만든다 — 누르면 그 자리에서 뜻
 * (유저테스트 2026-11-28, R1·R11: 용어를 따로 찾아가지 않고 글 안에서 바로 보고 싶다).
 */
export function withTerms(text: string, from: number, to: number, spans: TermSpan[] | undefined, onTerm: ((code: string) => void) | undefined, key: string): ReactNode[] {
  const out: ReactNode[] = []
  let cur = from
  if (onTerm)
    for (const [a, b, code] of spans ?? []) {
      if (a < cur || b > to) continue
      if (a > cur) out.push(text.slice(cur, a))
      out.push(
        <span
          key={`${key}-${a}`}
          className="tm"
          role="button"
          tabIndex={0}
          data-term={code}
          onClick={(e) => {
            e.stopPropagation() // 색칠한 문장 안의 용어: 문장이 아니라 용어를 연다
            onTerm(code)
          }}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return
            e.stopPropagation()
            onTerm(code)
          }}
        >
          {text.slice(a, b)}
        </span>,
      )
      cur = b
    }
  if (cur < to) out.push(text.slice(cur, to))
  return out
}

