import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { api, type DocTermOut, type GlossaryTermOut } from '../api/client'
import { AddDocButton } from '../components/AddDocButton'
import { ErrorBox, LoadingDots } from '../components/Card'
import { DocTermSheet, type TermPlace } from '../components/DocTermSheet'
import { Excerpt } from '../components/Excerpt'
import { SearchIcon } from '../components/Icons'
import { termQuote } from '../lib/docCache'
import { track } from '../lib/docs'
import { o1On } from '../lib/features'
import { byName, findInText, searchTerms } from '../lib/terms'
import { qk } from '../queryClient'
import { useStore } from '../store'
import { SampleChips } from './Docs'
import { Mascot } from '../components/Mascot'

const FOLD = 8 // 서류마다 먼저 보여 주는 용어 수

/** 용어 탭에 올리는 내 서류 한 건 */
type MyDoc = { id: number | null; title: string; label: string; sample: boolean; terms: { code: string; count: number; clause: string }[] }

/**
 * 용어 탭 (ADR-016): 넣은 서류에 나온 어려운 말을 쉬운 말로.
 *  · 내 서류 — 서류마다 그 서류에 실제로 나온 말만. 말마다 그 말이 적힌 원문 문장이 붙는다(문장은 서류를 넣은 기기에 있다)
 *  · 찾기 — 사전에 있으면 뜻을, 지금 보고 있는 서류에 있으면 그 문장을. 사전에 없는 말의 뜻은 지어내지 않는다
 *  · 전체 사전 — 임대차 · 등기부 · 세금 · 근로 · 지원사업 · 요금·과태료 · 공통
 * 피벗 전의 조직 말 학습(옵션 모듈 O1)은 기능 스위치가 켜진 빌드에서만 맨 아래에 들어가는 길이 보인다.
 */
export function Terms() {
  const s = useStore()
  const authed = !!s.tokens
  const [tab, setTab] = useState<'mine' | 'all'>('mine')
  const [domain, setDomain] = useState('')
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [sheet, setSheet] = useState<string | null>(null)
  const glossary = useQuery({ queryKey: qk.glossary(s.docLang), queryFn: () => api.docGlossary(s.docLang), staleTime: 3600_000 })
  const mine = useQuery({ queryKey: qk.docTerms, queryFn: api.docTerms, enabled: authed })
  const byCode = useMemo(() => new Map((glossary.data?.terms ?? []).map((t) => [t.code, t] as const)), [glossary.data])

  // 내 서류: 회원은 저장된 서류 전부, 비회원은 방금 점검한 한 건(저장하지 않는다)
  const docs: MyDoc[] = useMemo(() => {
    const cur = s.doc
    const fromCur = (d: NonNullable<typeof cur>): MyDoc => ({ id: d.id ?? null, title: d.title, label: d.doc_type_label, sample: d.sample, terms: (d.terms ?? []).map((t) => ({ code: t.code, count: t.count, clause: t.clause ?? '' })) })
    if (!authed) return cur ? [fromCur(cur)] : []
    const rows: MyDoc[] = (mine.data ?? []).map((d) => ({ id: d.document_id, title: d.title, label: d.doc_type_label, sample: d.sample, terms: d.terms }))
    return rows
  }, [authed, mine.data, s.doc])
  const counts = useMemo(() => {
    const m = new Map<string, number>()
    for (const d of docs) for (const t of d.terms) m.set(t.code, (m.get(t.code) ?? 0) + t.count)
    return m
  }, [docs])
  const total = docs.reduce((n, d) => n + d.terms.length, 0)

  /** 그 말이 나온 내 서류들 — 문장은 지금 화면의 서류(메모리)나 이 기기의 보관함에서 */
  const placesOf = (code: string): TermPlace[] =>
    docs
      .filter((d) => d.terms.some((t) => t.code === code))
      .map((d) => {
        const hit = d.terms.find((t) => t.code === code)!
        const live: DocTermOut | undefined = s.doc && (s.doc.id ?? null) === d.id ? (s.doc.terms ?? []).find((t) => t.code === code) : undefined
        const cached = d.id ? termQuote(d.id, code) : null
        return { docId: d.id, title: d.title, sample: d.sample, count: hit.count, clause: hit.clause, quote: live?.quote ?? cached?.quote ?? null, hl: live?.quote ? (live.hl ?? []) : (cached?.hl ?? []) }
      })
  const openTerm = (code: string, from: string) => {
    setSheet(code)
    track('term_open', { code, from, mine: counts.has(code) })
  }

  const q = s.termQuery
  const found = useMemo(() => searchTerms(glossary.data?.terms ?? [], q), [glossary.data, q])
  const here = useMemo(() => findInText(q, s.docText), [q, s.docText])
  const row = (t: GlossaryTermOut, extra: { count?: number; mine?: boolean }, from: string) => (
    <button key={t.code} className="term termrow" type="button" data-term={t.code} onClick={() => openTerm(t.code, from)}>
      <span className="body">
        <span className="t">
          {t.name}
          {t.name !== t.term && (
            <span className="muted small" data-nt="">
              {' ' + t.term}
            </span>
          )}
        </span>
        <span className="m">{t.easy}</span>
      </span>
      {extra.count ? (
        <span className="tcount" aria-label={`서류에 ${extra.count}번 나와요`}>
          ×{extra.count}
        </span>
      ) : extra.mine ? (
        <span className="tag teal">내 서류</span>
      ) : null}
    </button>
  )
  const term = sheet ? byCode.get(sheet) : undefined
  return (
    <section className="screen active" id="terms">
      <div className="appbar">
        <div>
          <h2>용어</h2>
          <div className="sub" id="termsSub">
            {docs.length ? `내 서류 ${docs.length}건 · 찾은 말 ${total}개` : '서류에 나온 어려운 말을 쉬운 말로'}
          </div>
        </div>
        {/* 넣은 서류가 없어 아래 카드에 '서류 넣기'가 있을 때는 같은 버튼을 숨긴다 */}
        {!(docs.length === 0 && !q.trim() && tab === 'mine') && <AddDocButton from="terms" />}
      </div>
      <div className="search">
        <SearchIcon />
        <input type="search" id="termSearch" value={q} maxLength={40} placeholder="모르는 말 찾기 (예: 근저당권, 가산세)" aria-label="용어 찾기" autoComplete="off" onChange={(e) => s.setTermQuery(e.target.value)} />
      </div>
      {glossary.isLoading && <LoadingDots label="용어 사전을 불러오는 중" />}
      {glossary.isError && <ErrorBox message="용어 사전을 불러오지 못했어요." onRetry={() => void glossary.refetch()} />}
      {glossary.data && q.trim() ? (
        <div style={{ marginTop: 12 }}>
          <h3 className="sec" style={{ marginTop: 4 }}>
            사전에서 찾은 말 <span className="muted">{found.length}</span>
          </h3>
          {found.length > 0 ? (
            <div className="stack" id="termFound" style={{ gap: 8 }}>
              {found.map((t) => row(t, { count: counts.get(t.code) }, 'search'))}
            </div>
          ) : (
            <div className="quote-box missing" id="termUnknown">
              {`‘${q.trim()}’은(는) 사전에 아직 없는 말이에요. 알쓸말은 뜻을 지어내지 않아요 — 서류에 나온 문장을 그대로 확인하고, 뜻은 서류를 보낸 곳이나 전문가에게 물어보세요.`}
            </div>
          )}
          <h3 className="sec">
            {`지금 보는 서류에서 ‘${q.trim()}’이(가) 나온 곳`} <span className="muted">{here.total}</span>
          </h3>
          {!s.docText ? (
            <p className="small muted">원문은 저장하지 않아요. 서류를 넣거나 다시 열면 이 말이 나온 문장을 찾아 드려요.</p>
          ) : here.total === 0 ? (
            <p className="small muted" id="termNoPlace">
              {`${s.doc?.title ?? '이 서류'}에는 이 글자 그대로는 나오지 않아요.`}
            </p>
          ) : (
            <div className="stack" id="termPlaces" style={{ gap: 10 }}>
              {here.places.map((p, i) => (
                <div className="term-place" key={i}>
                  <div className="small">
                    <b className="ink">{s.doc?.title}</b>
                  </div>
                  <Excerpt quote={p.text} hl={p.hl} sample={s.doc?.sample} />
                </div>
              ))}
              {here.total > here.places.length && <p className="small muted">{`${here.total - here.places.length}곳이 더 있어요. 서류를 열어 원문 전체에서 확인하세요.`}</p>}
            </div>
          )}
        </div>
      ) : glossary.data ? (
        <>
          <div className="seg" role="tablist" aria-label="용어 보기" id="termTabs" style={{ marginTop: 12 }}>
            <button type="button" role="tab" className={tab === 'mine' ? 'on' : ''} aria-selected={tab === 'mine'} data-v="mine" onClick={() => setTab('mine')}>
              내 서류{total > 0 && <span className="subcount">{total}</span>}
            </button>
            <button type="button" role="tab" className={tab === 'all' ? 'on' : ''} aria-selected={tab === 'all'} data-v="all" onClick={() => setTab('all')}>
              전체 사전<span className="subcount plain">{glossary.data.terms.length}</span>
            </button>
          </div>
          <div style={{ marginTop: 12 }}>
            {tab === 'all' ? (
              <>
                <div className="chips hscroll" role="radiogroup" aria-label="분야" id="termDomains">
                  {[{ code: '', label: '전체' }, ...glossary.data.domains].map((d) => (
                    <button key={d.code} className={'chip' + (d.code === domain ? ' on' : '')} type="button" role="radio" aria-checked={d.code === domain} data-v={d.code} onClick={() => setDomain(d.code)}>
                      {d.label}
                    </button>
                  ))}
                </div>
                <div className="stack" id="termAll" style={{ gap: 8, marginTop: 10 }}>
                  {glossary.data.terms
                    .filter((t) => !domain || t.domain === domain)
                    .slice()
                    .sort(byName)
                    .map((t) => row(t, { mine: counts.has(t.code) }, 'all'))}
                </div>
              </>
            ) : authed && mine.isLoading ? (
              <LoadingDots label="내 서류의 용어를 불러오는 중" />
            ) : docs.length === 0 ? (
              <>
                <div className="card hero" id="termsEmpty">
                  <h3 className="mascot-row">
                    <span>아직 넣은 서류가 없어요</span>
                    <Mascot size={32} />
                  </h3>
                  <p className="small" style={{ marginTop: 4 }}>
                    서류를 넣으면 거기 나온 어려운 말을 쉬운 말로 풀어 드려요.
                  </p>
                  <div style={{ marginTop: 12 }}>
                    <AddDocButton from="terms-empty" full />
                  </div>
                </div>
                <div className="stack" style={{ marginTop: 16 }}>
                  <span className="label ko">예시로 해 보기</span>
                  <SampleChips busy={s.docBusy} onPick={(smp) => void s.runAnalyze({ text: smp.text, source: 'sample', sample: smp.code })} />
                </div>
              </>
            ) : (
              <>
                {/* 건수는 위의 부제(내 서류 n건 · 찾은 말 n개)에 있다 */}
                <p className="small muted" id="termsSummary" style={{ marginTop: 4 }}>
                  누르면 쉬운 뜻과 서류 속 문장이 나와요.
                </p>
                {docs.map((d) => {
                  const key = String(d.id ?? 'trial')
                  const all = d.terms.filter((t) => byCode.has(t.code))
                  const list = open[key] ? all : all.slice(0, FOLD)
                  return (
                    <div className="term-doc" key={key} data-doc={d.id ?? ''}>
                      <div className="term-doc-head">
                        <div>
                          <div className="t">{d.title}</div>
                          <div className="m">{`${d.label} · 용어 ${all.length}개${d.id ? '' : ' · 체험(저장 안 됨)'}`}</div>
                        </div>
                        <button className="linkbtn" type="button" data-act="doc-open" onClick={() => (d.id ? void s.openDoc(d.id) : s.go('doc'))}>
                          서류 보기 ›
                        </button>
                      </div>
                      {all.length === 0 && <p className="small muted">이 서류에서는 사전에 있는 말을 찾지 못했어요. 모르는 말은 위에서 찾아보세요.</p>}
                      <div className="stack" style={{ gap: 8 }}>
                        {list.map((t) => row(byCode.get(t.code)!, { count: t.count }, 'mine'))}
                      </div>
                      {all.length > FOLD && (
                        <button className="foldbtn" type="button" aria-expanded={!!open[key]} data-act="term-fold" onClick={() => setOpen({ ...open, [key]: !open[key] })}>
                          <span>{open[key] ? '접기' : `더 보기 ${all.length - FOLD}개`}</span>
                          <span className="chev" aria-hidden="true">
                            ▾
                          </span>
                        </button>
                      )}
                    </div>
                  )
                })}
              </>
            )}
          </div>
        </>
      ) : null}
      {o1On(s.o1) && (
        <button className="item" type="button" id="btnOrgTerms" style={{ marginTop: 16 }} onClick={() => s.openTerms('lookup')}>
          <span>조직 말 학습 (옵션 모듈)</span>
          <span className="v">›</span>
        </button>
      )}
      {glossary.data && (
        <p className="small muted" style={{ marginTop: 16 }}>
          {`사전의 말 ${glossary.data.terms.length}개만 찾아요. 뜻풀이와 근거는 전문가 검수 전이고, 법이 바뀌면 기간·비율은 달라질 수 있어요. 알쓸말은 전문 자문·대행이 아니에요.`}
        </p>
      )}
      {term && (
        <DocTermSheet
          term={term}
          places={placesOf(term.code)}
          onClose={() => setSheet(null)}
          onWhere={(docId) => {
            setSheet(null)
            void s.showTermInDoc(docId, term.code)
          }}
        />
      )}
    </section>
  )
}
