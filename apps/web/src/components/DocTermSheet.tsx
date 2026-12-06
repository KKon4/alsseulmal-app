import type { DocTermOut, GlossaryTermOut } from '../api/client'
import { Excerpt } from './Excerpt'
import { Sheet } from './Sheet'

/** 그 말이 나온 내 서류 한 건 — 문장(quote)은 서류를 넣은 기기에만 있을 수 있다 */
export type TermPlace = { docId: number | null; title: string; sample: boolean; count: number; clause: string; quote: string | null; hl: unknown[][] }

/**
 * 용어 시트 (ADR-016): 쉬운 뜻 · 자세히 · 확인할 것 · 내 서류에서는(그 말이 적힌 원문 문장) · 근거.
 * 뜻풀이는 사람이 쓴 사전 문안이다(AI 0회 · 전문가 검수 전). 내 서류에 없는 말이면 그렇다고 적는다.
 */
export function DocTermSheet({
  term,
  places,
  onWhere,
  onClose,
}: {
  term: GlossaryTermOut | DocTermOut
  places: TermPlace[]
  onWhere: (docId: number | null) => void
  onClose: () => void
}) {
  const easy = 'easy' in term ? term.easy : term.explain
  const detail = 'detail' in term ? term.detail : ''
  const aliases = 'aliases' in term ? term.aliases : []
  const shown = places.slice(0, 3)
  return (
    <Sheet title={term.name} onClose={onClose} id="termSheet">
      <div className="row" style={{ gap: 6 }} data-term={term.code}>
        <span className="tag">{term.domain_label}</span>
        {places.length > 0 && <span className="tag teal">{`내 서류 ${places.length}건에 나와요`}</span>}
      </div>
      {term.name !== term.term && (
        <p className="small muted" style={{ marginTop: 8 }}>
          서류에 적힌 말:{' '}
          <b className="ink" data-nt="">
            {term.term}
          </b>
        </p>
      )}
      <p className="ink term-easy" style={{ marginTop: 10 }}>
        {easy}
      </p>
      {detail && <p className="term-detail">{detail}</p>}
      {term.check && (
        <p className="f-action">
          <b>확인할 것</b> {term.check}
        </p>
      )}
      <h4 className="term-h">내 서류에서는</h4>
      {places.length === 0 && <div className="quote-box missing">넣은 서류에는 이 말이 나오지 않았어요. 사전의 일반 설명이에요.</div>}
      {shown.map((p) => (
        <div className="term-place" key={String(p.docId) + p.title} data-doc={p.docId ?? ''}>
          <div className="small">
            <b className="ink">{p.title}</b>{' '}
            {p.clause && (
              <span className="dtag src">{`${p.clause}${p.sample ? ' (가상)' : ''}`}</span>
            )}
          </div>
          {p.quote ? (
            <Excerpt quote={p.quote} hl={p.hl} sample={p.sample} tr={{ docId: p.docId }} />
          ) : (
            <div className="quote-box missing">이 말이 적힌 문장은 서류를 넣은 기기에만 있어요. 설정에서 ‘원문 저장’을 켜면 어디서든 보여요.</div>
          )}
          <div className="row" style={{ justifyContent: 'space-between', marginTop: 6 }}>
            <span className="small muted">{p.count > 1 ? `이 서류에 ${p.count}번 나와요` : '이 서류에 한 번 나와요'}</span>
            <button className="linkbtn" type="button" data-act="term-where" onClick={() => onWhere(p.docId)}>
              원문에서 보기 ›
            </button>
          </div>
        </div>
      ))}
      {places.length > shown.length && <p className="small muted">{`다른 서류 ${places.length - shown.length}건에도 나와요.`}</p>}
      <div className="dl-tags" style={{ marginTop: 12 }}>
        {term.basis && <span className="dtag src">{`근거 ${term.basis}`}</span>}
        <span className="dtag warn">전문가 검수 전</span>
      </div>
      {aliases.length > 0 && (
        <p className="small muted" style={{ marginTop: 8 }}>
          같이 쓰는 말: <span data-nt="">{aliases.join(' · ')}</span>
        </p>
      )}
      <p className="small muted" style={{ marginTop: 10 }}>
        뜻풀이는 사람이 쓴 일반 설명이에요(AI 0회). 내 서류에서 실제로 어떻게 쓰였는지는 위의 원문 문장으로 확인하고, 중요한 결정은 전문가에게 확인하세요.
      </p>
    </Sheet>
  )
}
