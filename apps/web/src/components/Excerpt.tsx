import type { ReactNode } from 'react'
import { requestTr, useQuoteTr, type TrSrc, type TrWhy } from '../lib/quoteTr'
import { withTerms, type TermSpan } from '../lib/withTerms'
import { useStore } from '../store'

const KIND_LABEL: Record<string, string> = {
  date: '날짜',
  amount: '금액',
  qty: '범위를 정하는 말 (이상·이하·미만·까지…)',
  conj: '이어 주는 말 (및·또는·다만…)',
  neg: '부정·의무·허용 표현',
  comma: '나열의 쉼표',
  key: '이 신호가 걸린 자리',
  term: '이 말이 나온 자리',
}

type Span = { s: number; e: number; k: string }

/** [[시작, 끝, 종류]] → 앞에서부터, 글 안에 든 것만 */
function spansOf(hl: unknown[][] | undefined, len: number): Span[] {
  return (hl ?? [])
    .map((x) => ({ s: Number(x[0]), e: Number(x[1]), k: String(x[2] ?? 'key') }))
    .filter((x) => Number.isFinite(x.s) && Number.isFinite(x.e) && x.s >= 0 && x.e > x.s && x.e <= len)
    .sort((a, b) => a.s - b.s)
}

/**
 * 원문 발췌 + 결정적 디테일 강조 (R2 원문 대조 하이라이트, R3 날짜 강조).
 * hl = [[시작, 끝, 종류]] — 발췌 안의 위치. 종류: date·amount·qty·conj·neg·comma·key·term(용어)
 * terms 를 주면 발췌 안의 사전 용어에 밑줄을 긋고, 누르면 onTerm 을 부른다.
 * tr 를 주면 설명 언어가 한국어가 아닐 때 원문 아래에 그 언어의 번역을 함께 보여 준다 (유저테스트 R4, ADR-019) —
 * 근거로 보여 주는 자리(확인할 곳 · 기한 카드 · 용어 시트 · 질문 답)만 준다. 원문은 그대로 위에 둔다.
 */
export function Excerpt({
  quote,
  hl,
  sample,
  prefix = '원문',
  terms,
  onTerm,
  tr,
}: {
  quote: string
  hl?: unknown[][]
  sample?: boolean
  prefix?: string
  terms?: TermSpan[]
  onTerm?: (code: string) => void
  tr?: TrSrc
}) {
  const out: ReactNode[] = []
  let cur = 0
  spansOf(hl, quote.length).forEach((sp, i) => {
    if (sp.s < cur) return // 겹치는 조각은 건너뛴다
    out.push(...withTerms(quote, cur, sp.s, terms, onTerm, 'p' + i))
    out.push(
      <mark key={i} className={'hl hl-' + sp.k} title={KIND_LABEL[sp.k] ?? ''}>
        {withTerms(quote, sp.s, sp.e, terms, onTerm, 'm' + i)}
      </mark>,
    )
    cur = sp.e
  })
  out.push(...withTerms(quote, cur, quote.length, terms, onTerm, 'end'))
  return (
    <div className="quote-box" data-sample={sample ? 'true' : undefined}>
      <span className="q-label">{sample ? '[가상 예시 원문]' : prefix}</span> <span lang="ko">{out}</span>
      {tr && <QuoteTr quote={quote} src={tr} />}
    </div>
  )
}

const NO_TR: Record<TrWhy, string> = {
  mismatch: '번역의 숫자·날짜·부정 표현이 원문과 달라 숨겼어요. 원문을 기준으로 보세요.',
  off: '지금은 AI 번역을 쓸 수 없어요. 원문을 기준으로 보세요.',
  failed: '번역을 불러오지 못했어요.',
  busy: '번역 요청이 많아 지금은 받지 못했어요. 나중에 다시 시도하세요.',
  long: '발췌가 너무 길어 번역하지 않았어요. 원문을 기준으로 보세요.',
}

/** 원문 아래의 번역 한 줄 — 통과한 번역 · 번역하는 중 · 없는 까닭(다시 시도) */
function QuoteTr({ quote, src }: { quote: string; src: TrSrc }) {
  const lang = useStore((s) => s.docLang)
  const st = useQuoteTr(lang, quote, src)
  if (!st) return null
  if (st.s === 'ok') {
    const out: ReactNode[] = []
    let cur = 0
    spansOf(st.hl, st.t.length).forEach((sp, i) => {
      if (sp.s < cur) return
      out.push(st.t.slice(cur, sp.s))
      out.push(
        <mark key={i} className={'hl hl-' + sp.k} title={KIND_LABEL[sp.k] ?? ''}>
          {st.t.slice(sp.s, sp.e)}
        </mark>,
      )
      cur = sp.e
    })
    out.push(st.t.slice(cur))
    return (
      <div className="q-tr" data-state="ok">
        <span className="q-label tr">AI 번역 · 참고용</span>{' '}
        <span className="q-tr-t" lang={lang}>
          {out}
        </span>
      </div>
    )
  }
  if (st.s === 'loading')
    return (
      <div className="q-tr" data-state="loading" role="status">
        <span className="q-note">번역하는 중…</span>
      </div>
    )
  const again = st.why === 'failed' || st.why === 'busy'
  return (
    <div className="q-tr" data-state={st.why}>
      <span className="q-note">
        {NO_TR[st.why]}
        {again && (
          <>
            {' '}
            <button className="linkbtn" type="button" onClick={() => requestTr(lang, [quote], src, true)}>
              다시 시도
            </button>
          </>
        )}
      </span>
    </div>
  )
}

/** 강조 색이 무엇을 뜻하는지 ('어떻게 찾았나요?' 시트) */
export function ExcerptLegend() {
  return (
    <p className="hl-legend small muted">
      <mark className="hl hl-date">날짜</mark> <mark className="hl hl-amount">금액</mark> <mark className="hl hl-qty">이상·미만·까지</mark>{' '}
      <mark className="hl hl-conj">및·또는</mark> <mark className="hl hl-neg">않는다·할 수 있다</mark> — 쉬운 설명에서 빠지기 쉬운 부분이에요. 원문 그대로 확인하세요.
    </p>
  )
}
