import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { api, errFull, type DeadlineOut, type DocQaOut, type DocTermOut, type FindingOut } from '../api/client'
import { ErrorBox, LoadingDots } from '../components/Card'
import { DeadlineCard } from '../components/DeadlineCard'
import { HowSheet } from '../components/DocSheets'
import { DocTermSheet } from '../components/DocTermSheet'
import { Excerpt } from '../components/Excerpt'
import { BackIcon, MicIcon } from '../components/Icons'
import { LoginSheet } from '../components/LoginSheet'
import { Mascot } from '../components/Mascot'
import { ExpertSheet } from '../components/Sheets'
import { mergeQuotes } from '../lib/docCache'
import { loadChecks, saveChecks } from '../lib/docChecks'
import { ddayClass, dueText, sentences, SEVERITY, track, VIEWPOINT } from '../lib/docs'
import { requestTr, type TrSrc } from '../lib/quoteTr'
import { useMe } from '../lib/useMe'
import { useVoice } from '../lib/useVoice'
import { withTerms, type TermSpan } from '../lib/withTerms'
import { qk } from '../queryClient'
import { useStore } from '../store'

const SOURCE: Record<string, string> = { paste: '붙여넣기', photo: '사진', pdf: '파일', voice: '말로 입력', sample: '예시 문서' }
const SEV_KEYS = ['high', 'mid', 'low', 'info'] as const
type Sev = (typeof SEV_KEYS)[number]
const NEXT_N = 3 // 결과 화면에 한 줄씩 보여 주는 기한 수 — 나머지와 자세한 카드는 기한 탭에

/**
 * 점검 결과 (R2) — 두 화면 안으로 (유저테스트 2026-11-28: "길어서 주요 내용이 눈에 안 들어온다", docs/usertest-1128/02-improvement-plan.md U1).
 *  한눈에(숫자는 누르는 칩) → 확인할 곳(접힌 줄 — 제목만 훑고 눌러서 편다, 한 번에 하나) → 서명·납부 전 체크(누르는 체크)
 *  → 기한(한 줄씩 — 자세한 카드는 기한 탭) → 용어 · 원문 전체(접힘) → 질문.
 *  · 펼친 항목: 쉬운 설명(문장마다 줄, 첫 문장 굵게) + 원문 발췌(결정적 낱말 강조 · 용어 밑줄) + 확인할 것 + 근거 · 확신도
 *  · 발췌의 '원문에서 보기'로 원문 전체의 그 문장으로 간다. 원문의 밑줄 친 말을 누르면 그 자리에서 뜻이 나온다
 *  · 규칙으로 찾은 결과가 먼저 뜨고 AI의 쉬운 설명·추가 발견은 뒤에 합쳐진다 — 원문과 맞지 않는 AI 답은 서버가 버린다
 */
export function DocView() {
  const s = useStore()
  const qc = useQueryClient()
  const me = useMe().data
  const doc = s.doc
  const docKey = doc ? `${doc.id ?? 'trial'}:${doc.title}:${doc.created_at ?? ''}` : ''
  const [openCode, setOpenCode] = useState<string | null>(null) // 처음에는 아무것도 펴지 않는다
  const [sev, setSev] = useState<Sev | ''>('')
  const [more, setMore] = useState(false)
  const [full, setFull] = useState(!!s.termFocus)
  const [jump, setJump] = useState<string | null>(null)
  const [expert, setExpert] = useState<string | null>(null)
  const [termSheet, setTermSheet] = useState<string | null>(null)
  const [how, setHow] = useState(false)
  const [openDl, setOpenDl] = useState<string | null>(null)
  const [checks, setChecks] = useState<number[]>(() => loadChecks(doc?.id))
  // 다른 서류로 바뀌면 처음 상태로
  useEffect(() => {
    setOpenCode(null)
    setSev('')
    setMore(false)
    setJump(null)
    setOpenDl(null)
    setChecks(loadChecks(useStore.getState().doc?.id))
  }, [docKey])
  // 용어 시트의 '원문에서 보기' → 원문 전체를 펴고 그 말이 처음 나온 자리로
  useEffect(() => {
    if (!s.termFocus) return
    setFull(true)
    const t = window.setTimeout(() => document.querySelector('#fullText mark.hl-term, #termFocusNote')?.scrollIntoView?.({ block: 'center' }), 60)
    return () => window.clearTimeout(t)
  }, [s.termFocus])
  // 발췌의 '원문에서 보기' → 그 문장으로 가서 잠깐 짚어 준다
  useEffect(() => {
    if (!jump) return
    const go = window.setTimeout(() => document.querySelector('#fullText mark.jump')?.scrollIntoView?.({ block: 'center', behavior: 'smooth' }), 60)
    const off = window.setTimeout(() => setJump(null), 2600)
    return () => {
      window.clearTimeout(go)
      window.clearTimeout(off)
    }
  }, [jump])
  const text = s.docText
  const terms = useMemo(() => doc?.terms ?? [], [doc])
  // 이 서류의 모든 용어 자리 [시작, 끝, 코드] (원문 위치 · 앞에서부터)
  const termSpans = useMemo<TermSpan[]>(() => terms.flatMap((t) => (t.spans ?? []).map((sp) => [sp[0], sp[1], t.code] as TermSpan)).sort((a, b) => a[0] - b[0]), [terms])
  // 원문과 번역을 함께 (유저테스트 R4): 확인할 곳·기한의 발췌는 결과가 오자마자 번역을 미리 받아 둔다 — 펼쳤을 때 기다리지 않게.
  // 설명 언어가 한국어면 아무것도 하지 않는다. AI가 더한 항목의 발췌는 결과가 바뀔 때 빠진 것만 더 받는다
  const lang = s.docLang
  const trSig = useMemo(
    () => (doc ? [...doc.findings.map((f) => f.quote), ...doc.deadlines.map((d) => d.quote)].filter((q): q is string => !!q).join('\u0002') : ''),
    [doc],
  )
  const trDocId = doc?.id ?? null
  const trDocType = doc?.doc_type ?? null
  useEffect(() => {
    if (trSig && lang !== 'ko') requestTr(lang, trSig.split('\u0002'), { docId: trDocId, docType: trDocType })
  }, [trSig, lang, trDocId, trDocType])
  if (!doc)
    return (
      <section className="screen active" id="doc">
        <div className="appbar">
          <h2>점검 결과</h2>
        </div>
        {s.docBusy ? <LoadingDots label="서류를 여는 중" /> : <ErrorBox message="보여 줄 서류가 없어요. 문서 탭에서 다시 골라 주세요." onRetry={() => s.go('docs')} />}
      </section>
    )
  const alert = me ? { on: me.notify.deadline !== false, time: me.notify.deadline_time ?? '09:00' } : null
  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: qk.deadlines })
    if (!doc.id) return
    try {
      const fresh = mergeQuotes(await api.doc(doc.id))
      // 기한의 상태(완료·스누즈·날짜)만 새로 받는다 — 방금 분석한 발췌·원문은 화면에 있는 것을 그대로 둔다
      const quotes = new Map(doc.deadlines.map((d) => [d.code, d] as const))
      useStore.setState({
        doc: { ...doc, deadlines: fresh.deadlines.map((d) => ({ ...d, quote: d.quote ?? quotes.get(d.code)?.quote ?? null, hl: d.hl?.length ? d.hl : (quotes.get(d.code)?.hl ?? []) })) },
      })
    } catch {
      /* 다음에 열 때 다시 */
    }
  }
  /** 발췌 안에서 용어가 나온 자리 — 원문 위치로 찾는다. 원문이 없거나 발췌가 그 조각과 다르면 글자로 다시 찾고, 못 찾으면 밑줄을 긋지 않는다 */
  const quoteTerms = (quote: string | null | undefined, start?: number | null, end?: number | null): TermSpan[] => {
    if (!quote || !text) return []
    const base = typeof start === 'number' && typeof end === 'number' && end > start && text.slice(start, end) === quote ? start : text.indexOf(quote)
    if (base < 0) return []
    return termSpans.filter((sp) => sp[0] >= base && sp[1] <= base + quote.length).map((sp) => [sp[0] - base, sp[1] - base, sp[2]] as TermSpan)
  }
  const openTerm = (code: string) => {
    setTermSheet(code)
    track('term_open', { code, from: 'inline', mine: true })
  }
  const toggle = (f: FindingOut) => {
    const next = openCode === f.code ? null : f.code
    setOpenCode(next)
    if (next) {
      track('finding_open', { code: f.code, severity: f.severity, origin: f.origin })
      if (f.quote) track('quote_view', { code: f.code, kind: 'finding' })
    }
  }
  /** '한눈에'의 등급 칩: 그 등급만 남기고 확인할 곳으로 */
  const pickSev = (k: Sev | '') => {
    setSev(sev === k ? '' : k)
    setOpenCode(null)
    window.setTimeout(() => document.getElementById('docFindings')?.scrollIntoView?.({ block: 'start', behavior: 'smooth' }), 40)
  }
  /** 원문의 색칠한 문장을 누르면 그 확인할 곳이 펼쳐진다 (접힌 쪽에 있어도) */
  const pickFromText = (code: string) => {
    setSev('')
    setMore(true)
    setOpenCode(code)
    window.setTimeout(() => document.querySelector(`#doc .finding[data-code="${code}"]`)?.scrollIntoView?.({ block: 'center', behavior: 'smooth' }), 60)
  }
  const toSource = (code: string) => {
    if (!full) track('fulltext_view', { doc_type: doc.doc_type })
    if (s.termFocus) s.setTermFocus(null)
    setFull(true)
    setJump(code)
  }
  const tick = (i: number) => {
    const next = checks.includes(i) ? checks.filter((x) => x !== i) : [...checks, i]
    setChecks(next)
    saveChecks(doc.id, next)
  }
  const c = doc.counts
  const list = doc.findings.filter((f) => !sev || f.severity === sev)
  let main = sev ? list : list.filter((f) => f.severity === 'high' || f.severity === 'mid')
  if (!sev && !main.length) main = list.slice(0, 3)
  const rest = list.filter((f) => !main.includes(f))
  const minor = rest.every((f) => f.severity === 'low' || f.severity === 'info')
  const focus = s.termFocus ? terms.find((t) => t.code === s.termFocus) : undefined
  const focusSpans = focus?.spans ?? []
  const sheetTerm = termSheet ? terms.find((t) => t.code === termSheet) : undefined
  const viewpoint = VIEWPOINT[doc.doc_type]
  const nDone = doc.checklist.filter((_, i) => checks.includes(i)).length
  const trSrc: TrSrc = { docId: doc.id ?? null, docType: doc.doc_type }
  const finding = (f: FindingOut) => {
    const sv = SEVERITY[f.severity]
    const open = openCode === f.code
    const inText = !!text && typeof f.start === 'number' && typeof f.end === 'number' && f.end > f.start && f.start >= 0
    return (
      <div key={f.code} className={'finding sev-' + f.severity + (open ? ' open' : '')} data-code={f.code}>
        <button className="f-head" type="button" aria-expanded={open} onClick={() => toggle(f)}>
          <span className={'tag ' + sv.cls}>{sv.label}</span>
          <span className="f-title">{f.title}</span>
          <span className="chev" aria-hidden="true">
            ▾
          </span>
        </button>
        {open && (
          <div className="f-body">
            <div className="f-explain">
              {sentences(f.explain).map((x, i) => (
                <p key={i} className={i === 0 ? 'lead' : undefined}>
                  {x}
                </p>
              ))}
            </div>
            {f.ai_note && (
              <p className="ai-note">
                <b>이 문서에서는</b> {f.ai_note} <span className="tag">AI · 원문 대조 통과</span>
              </p>
            )}
            {f.quote ? (
              <>
                <Excerpt quote={f.quote} hl={f.hl} sample={doc.sample} terms={quoteTerms(f.quote, f.start, f.end)} onTerm={openTerm} tr={trSrc} />
                {inText && (
                  <button className="linkbtn tosrc" type="button" onClick={() => toSource(f.code)}>
                    원문에서 보기 ›
                  </button>
                )}
              </>
            ) : f.origin === 'rule' && f.basis.includes('원문') ? (
              <div className="quote-box missing">원문 발췌는 서류를 넣은 기기에만 있어요. 설정에서 ‘원문 저장’을 켜면 어디서든 보여요.</div>
            ) : (
              <div className="quote-box missing">이 항목은 문서에 해당 문장이 ‘보이지 않아서’ 나온 것이에요. 서류의 일부만 넣었다면 다른 쪽에 있을 수 있어요.</div>
            )}
            {f.more > 0 && <p className="small muted">{`같은 내용이 ${f.more}곳 더 있어요.`}</p>}
            {f.action && (
              <p className="f-action">
                <b>확인할 것</b> {f.action}
              </p>
            )}
            <div className="dl-tags">
              {f.basis && <span className="dtag src">{`근거 ${f.basis}`}</span>}
              <span className="dtag">{`확신도 ${f.conf_label}`}</span>
              {f.origin === 'ai' && <span className="dtag warn">AI 추가 발견 · 확인 필요</span>}
              {f.expert && <span className="dtag warn">전문가 확인 필요</span>}
            </div>
            {f.expert && (
              <button className="btn soft sm" type="button" style={{ marginTop: 8, alignSelf: 'flex-start' }} onClick={() => setExpert(f.title)}>
                전문가에게 확인하기
              </button>
            )}
          </div>
        )}
      </div>
    )
  }
  const shownDl = doc.deadlines.slice(0, NEXT_N)
  const openedDl = openDl ? doc.deadlines.find((d) => d.code === openDl) : undefined
  return (
    <section className="screen active" id="doc">
      <div className="appbar">
        <div className="row" style={{ gap: 2, flexWrap: 'nowrap' }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => s.go('docs')}>
            <BackIcon />
          </button>
          <div>
            <h2>{doc.title}</h2>
            <div className="sub">
              {doc.doc_type_label} · {SOURCE[doc.source] ?? doc.source} · {doc.saved ? '결과 저장됨' : '체험 · 저장 안 됨'}
            </div>
          </div>
        </div>
      </div>
      {doc.sample && (
        <p className="notice" role="note">
          가상 예시 문서예요 — 이름·금액은 지어낸 것이에요.
        </p>
      )}
      {s.docNote && (
        <p className="notice plain" role="note" id="readNote">
          {`${s.docNote} 날짜·금액은 원본과 맞춰 보세요.`}
        </p>
      )}
      {doc.warnings.map((w) => (
        <p key={w} className="notice warn" role="note">
          {w}
        </p>
      ))}
      {doc.doc_type === 'unknown' && (
        <p className="notice plain" role="note" id="unknownNote">
          처음 보는 종류의 서류예요. 날짜·금액·용어와 공통으로 볼 곳은 찾아 드리지만, 이 종류에 맞춘 점검 규칙은 아직 없어요.
        </p>
      )}
      {/* 한눈에 — 숫자는 누르는 칩: 누르면 그 자리로 간다 */}
      <div className="card result" id="docSummary">
        <p className="ink sum">{doc.summary}</p>
        <div className="row jumpchips" role="group" aria-label="바로 가기">
          {SEV_KEYS.filter((k) => (c[k] ?? 0) > 0).map((k) => (
            <button key={k} type="button" className={'tag ' + SEVERITY[k].cls + ' jumpchip' + (sev === k ? ' on' : '')} aria-pressed={sev === k} data-jump={'sev:' + k} onClick={() => pickSev(k)}>
              {`${SEVERITY[k].label} ${c[k]}`}
            </button>
          ))}
          {doc.deadlines.length > 0 && (
            <button type="button" className="tag yellow jumpchip" data-jump="deadlines" onClick={() => document.getElementById('docDeadlines')?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })}>
              {`기한 ${doc.deadlines.length}`}
            </button>
          )}
          {terms.length > 0 && (
            <button type="button" className="tag jumpchip" data-jump="terms" onClick={() => s.go('terms')}>
              {`용어 ${terms.length}`}
            </button>
          )}
        </div>
        {doc.facts.length > 0 && (
          <div className="facts">
            {doc.facts.map((f) => (
              <span key={f.key}>
                {f.label} <b data-nt="">{f.value}</b>
              </span>
            ))}
          </div>
        )}
        {viewpoint && (
          <p className="viewpoint" id="docViewpoint">
            {viewpoint}
          </p>
        )}
        <AiStatus />
      </div>

      {/* 확인할 곳 — 접힌 줄. '위험 높음·주의'를 먼저, 나머지는 더 보기 */}
      <div className="sechead" id="docFindings">
        <h3 className="sec">
          서명·납부 전에 확인할 곳 <span className="muted">{doc.findings.length}</span>
        </h3>
        <button
          className="linkbtn"
          type="button"
          id="btnHow"
          onClick={() => {
            track('how_open', { doc_type: doc.doc_type })
            setHow(true)
          }}
        >
          어떻게 찾았나요?
        </button>
      </div>
      {/* 캐릭터 '살피'(살핌 — 입이 없다)는 이 한 줄의 글머리에만. 등급에 따라 바뀌지 않고, 항목 줄·원문에는 두지 않는다 (03-mascot-plan.md 6장) */}
      {doc.findings.length > 0 ? (
        <p className="small muted mascot-lead" id="findingsWhy">
          <Mascot mood="look" />
          잘못됐다는 뜻이 아니에요 — 한 번 더 볼 곳이에요.
        </p>
      ) : (
        <p className="small muted mascot-lead" id="findingsNone">
          <Mascot mood="look" />
          규칙으로 찾은 확인할 곳이 없어요. 그래도 날짜와 금액은 원문 그대로 확인하세요.
        </p>
      )}
      {sev && (
        <p className="small filterline" id="sevFilterNote">
          <span>{`‘${SEVERITY[sev].label}’만 보는 중`}</span>{' '}
          <button className="linkbtn" type="button" onClick={() => pickSev('')}>
            모두 보기
          </button>
        </p>
      )}
      <div className="stack findings" id="findingsMain">
        {main.map(finding)}
      </div>
      {rest.length > 0 && (
        <>
          <button className="acc foldbtn" type="button" aria-expanded={more} id="btnMoreFindings" onClick={() => setMore(!more)}>
            <span>{`${minor ? '참고·알아 두기' : '나머지'} ${rest.length}곳 더 보기`}</span>
            <span className="chev" aria-hidden="true">
              ▾
            </span>
          </button>
          {more && (
            <div className="stack findings" id="findingsRest">
              {rest.map(finding)}
            </div>
          )}
        </>
      )}

      {/* 서명·납부 전 체크 — 확인할 곳 바로 아래, 누르는 체크 (표시는 이 기기에만 남는다) */}
      {doc.checklist.length > 0 && (
        <>
          <h3 className="sec" id="docChecklist">
            서명·납부 전 체크{' '}
            <span className="muted">
              {nDone}/{doc.checklist.length}
            </span>
          </h3>
          <div className="checks sign">
            {doc.checklist.map((item, i) => {
              const on = checks.includes(i)
              return (
                <button key={item} type="button" className={'check sign' + (on ? ' on' : '')} role="checkbox" aria-checked={on} onClick={() => tick(i)}>
                  <span className={'cb' + (on ? ' done' : '')} aria-hidden="true">
                    {on ? '✓' : ''}
                  </span>
                  <span className="check-t">{item}</span>
                </button>
              )
            })}
          </div>
        </>
      )}

      {/* 기한 — 한 줄씩. 자세한 카드(발췌·출처·알림)는 기한 탭에. 체험(저장 안 됨)은 줄을 누르면 그 자리에서 카드로 */}
      <h3 className="sec" id="docDeadlines">
        기한 <span className="muted">{doc.deadlines.length}</span>
      </h3>
      {doc.deadlines.length === 0 ? (
        <p className="small muted">날짜가 적힌 기한을 찾지 못했어요.</p>
      ) : (
        <>
          <div className="dl-rows">
            {shownDl.map((d) => (
              <DlRow
                key={d.id ?? d.code}
                d={d}
                open={openDl === d.code}
                onClick={() => {
                  if (doc.saved && d.id != null) s.openDeadline(d.id)
                  else setOpenDl(openDl === d.code ? null : d.code)
                }}
              />
            ))}
          </div>
          {openedDl && (
            <div style={{ marginTop: 8 }} id="docDeadlineOpen">
              <DeadlineCard key={openedDl.code} d={openedDl} alert={alert} focus onChanged={() => void refresh()} />
            </div>
          )}
          {doc.saved ? (
            <button className="rowlink" type="button" id="btnToDeadlines" onClick={() => s.openDeadline(null)}>
              <span>{doc.deadlines.length > NEXT_N ? `기한 ${doc.deadlines.length}건 모두 보기` : '기한 탭에서 보기'}</span>
              <span className="v">출처 · 알림 ›</span>
            </button>
          ) : (
            <button className="btn primary full" type="button" style={{ marginTop: 10 }} id="btnSaveDeadlines" onClick={() => s.requireLogin('deadlines')}>
              로그인하고 기한 카드로 저장 · 알림 받기
            </button>
          )}
        </>
      )}

      {/* 용어 — 칩 묶음 대신 한 줄. 뜻은 원문의 밑줄 친 말을 눌러 그 자리에서 본다 */}
      <div className="rowpair">
        {terms.length > 0 && (
          <button className="rowlink" type="button" id="btnToTerms" onClick={() => s.go('terms')}>
            <span>용어</span>
            <span className="v">{`${terms.length}개 ›`}</span>
          </button>
        )}
        {text && (
          <button
            className="rowlink"
            type="button"
            aria-expanded={full}
            id="btnFullText"
            onClick={() => {
              if (!full) track('fulltext_view', { doc_type: doc.doc_type })
              else if (s.termFocus) s.setTermFocus(null)
              setFull(!full)
            }}
          >
            <span>원문 전체</span>
            <span className="v">{full ? '접기 ▴' : '보기 ▾'}</span>
          </button>
        )}
      </div>
      {!text && <p className="small muted">원문은 저장하지 않아 지금은 볼 수 없어요. 서류를 다시 넣거나, 설정에서 ‘원문 저장’을 켜고 점검하면 원문과 대조할 수 있어요.</p>}
      {focus && (
        <p className="notice plain" role="note" id="termFocusNote">
          {text && focusSpans.length > 0
            ? `‘${focus.name}’이(가) 나온 곳 ${focusSpans.length}곳을 표시했어요. `
            : `‘${focus.name}’이(가) 나온 자리는 원문이 있을 때만 표시할 수 있어요(원문은 저장하지 않아요). `}
          <button className="linkbtn" type="button" onClick={() => s.setTermFocus(null)}>
            모든 표시로 돌아가기
          </button>
        </p>
      )}
      {text && full && (
        <>
          {!focus && (
            <p className="small muted" id="fullTextHint">
              색칠한 문장을 누르면 그 확인할 곳이, 밑줄 친 말을 누르면 뜻이 나와요.
            </p>
          )}
          <FullText text={text} findings={doc.findings} focus={focus} terms={termSpans} jump={jump} onPick={pickFromText} onTerm={openTerm} />
        </>
      )}

      {text && <Ask text={text} docType={doc.doc_type} docId={doc.id ?? null} />}

      <p className="small muted" style={{ marginTop: 12 }} id="docDisclaimer">
        {doc.disclaimer}
      </p>
      {expert && <ExpertSheet title={expert} onClose={() => setExpert(null)} />}
      {how && <HowSheet docType={doc.doc_type} onClose={() => setHow(false)} />}
      {sheetTerm && (
        <DocTermSheet
          term={sheetTerm}
          places={[{ docId: doc.id ?? null, title: doc.title, sample: doc.sample, count: sheetTerm.count, clause: sheetTerm.clause, quote: sheetTerm.quote ?? null, hl: sheetTerm.hl ?? [] }]}
          onClose={() => setTermSheet(null)}
          onWhere={() => {
            setTermSheet(null)
            s.setTermFocus(sheetTerm.code)
          }}
        />
      )}
      <LoginSheet />
    </section>
  )
}

/** 기한 한 줄: 이름 · (원문에 없으면) 확인 필요 · 날짜 · D-day */
function DlRow({ d, open, onClick }: { d: DeadlineOut; open: boolean; onClick: () => void }) {
  const sure = d.provenance === 'sourced' || d.provenance === 'user' || d.verified
  return (
    <button className={'dl-row' + (d.done ? ' done' : '')} type="button" data-code={d.code} aria-expanded={d.id == null ? open : undefined} onClick={onClick}>
      <span className="dl-row-t">{d.title}</span>
      {!sure && !d.done && <span className="dtag warn">확인 필요</span>}
      <span className="dl-row-d">{dueText(d)}</span>
      <span className={'dday ' + ddayClass(d)}>{d.done ? '완료' : d.dlabel}</span>
    </button>
  )
}

function AiStatus() {
  const ai = useStore((s) => s.docAi)
  const note = useStore((s) => s.doc?.llm.note ?? '')
  const used = useStore((s) => !!s.doc?.llm.used)
  if (ai === 'loading')
    return (
      <p className="ai-status" role="status">
        <span className="loadingdots" aria-hidden="true" style={{ minHeight: 16 }}>
          <i></i>
          <i></i>
          <i></i>
        </span>{' '}
        AI가 쉬운 설명을 덧붙이는 중이에요 — 아래 결과는 규칙으로 먼저 찾은 것이에요
      </p>
    )
  if (note || used) return <p className="ai-status">{note || 'AI의 쉬운 설명이 반영돼 있어요.'}</p>
  if (ai === 'failed') return <p className="ai-status">AI 설명을 불러오지 못했어요. 규칙으로 찾은 결과만 보여 드려요.</p>
  return null
}

/**
 * 원문 전체: 확인할 곳이 걸린 문장은 색칠(누르면 그 항목), 사전의 용어는 밑줄(누르면 뜻).
 * 용어를 골라 들어오면(용어 시트의 '원문에서 보기') 그 말이 나온 자리만 표시한다.
 */
function FullText({
  text,
  findings,
  focus,
  terms,
  jump,
  onPick,
  onTerm,
}: {
  text: string
  findings: FindingOut[]
  focus?: DocTermOut
  terms: TermSpan[]
  jump: string | null
  onPick: (code: string) => void
  onTerm: (code: string) => void
}) {
  const parts = useMemo(() => {
    const focusSpans = focus?.spans ?? []
    if (focusSpans.length > 0) {
      const marks: ReactNode[] = []
      let at = 0
      focusSpans.forEach(([a, b], i) => {
        if (a < at || b > text.length) return
        if (a > at) marks.push(text.slice(at, a))
        marks.push(
          <mark key={i} className="hl hl-term">
            {text.slice(a, b)}
          </mark>,
        )
        at = b
      })
      if (at < text.length) marks.push(text.slice(at))
      return marks
    }
    const spans = findings
      .filter((f) => typeof f.start === 'number' && typeof f.end === 'number' && (f.end as number) > (f.start as number))
      .map((f) => ({ s: f.start as number, e: f.end as number, f }))
      .sort((a, b) => a.s - b.s)
    const out: ReactNode[] = []
    let cur = 0
    for (const sp of spans) {
      if (sp.s < cur || sp.e > text.length) continue
      out.push(...withTerms(text, cur, sp.s, terms, onTerm, 'p' + sp.s))
      out.push(
        <mark
          key={sp.f.code}
          className={'ft-mark sev-' + sp.f.severity + (jump === sp.f.code ? ' jump' : '')}
          title={sp.f.title}
          role="button"
          tabIndex={0}
          data-code={sp.f.code}
          onClick={() => onPick(sp.f.code)}
          onKeyDown={(e) => e.key === 'Enter' && onPick(sp.f.code)}
        >
          {withTerms(text, sp.s, sp.e, terms, onTerm, 'm' + sp.s)}
        </mark>,
      )
      cur = sp.e
    }
    out.push(...withTerms(text, cur, text.length, terms, onTerm, 'end'))
    return out
  }, [text, findings, focus, terms, jump, onPick, onTerm])
  return (
    <div className="fulltext" id="fullText" aria-label="원문 전체" data-term={focus?.code}>
      {parts}
    </div>
  )
}

/** 문서에 근거한 질문 (타이핑·음성). 근거 인용이 원문에서 확인된 답만 보여 준다 */
function Ask({ text, docType, docId }: { text: string; docType: string; docId: number | null }) {
  const s = useStore()
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState<DocQaOut | null>(null)
  const [err, setErr] = useState('')
  const voice = useVoice(s.docLang, (t) => setQ((cur) => (cur ? cur + ' ' : '') + t))
  const ask = async (e?: FormEvent) => {
    e?.preventDefault()
    const question = q.trim()
    if (question.length < 2 || busy) return
    setBusy(true)
    setErr('')
    setRes(null)
    track('qa_ask', { doc_type: docType, voice: voice.listening })
    voice.stop()
    try {
      setRes(await api.docQa({ text, question, doc_type: docType, lang: s.docLang, level: s.docLevel }))
    } catch (e2) {
      setErr(errFull(e2))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="ask" id="docAsk" role="group" aria-label="이 서류에 대해 물어보기">
      <form className="row" style={{ flexWrap: 'nowrap' }} onSubmit={ask}>
        <input type="text" id="docQuestion" value={q} maxLength={300} placeholder="예: 기한을 넘기면 어떻게 되나요?" aria-label="서류에 대한 질문" onChange={(e) => setQ(e.target.value)} />
        <button
          className={'iconbtn' + (voice.listening ? ' on' : '')}
          type="button"
          aria-label={voice.listening ? '음성 질문 멈추기' : '음성으로 질문'}
          aria-pressed={voice.listening}
          onClick={() => {
            if (voice.listening) voice.stop()
            else {
              const reason = voice.start()
              if (reason) s.showToast(reason)
            }
          }}
        >
          <MicIcon />
        </button>
        <button className="btn primary" type="submit" id="btnAsk" disabled={busy || q.trim().length < 2}>
          물어보기
        </button>
      </form>
      {busy && <LoadingDots label="답을 찾는 중" />}
      {err && <ErrorBox message={err} />}
      {res && (
        <div className="card" style={{ marginTop: 10 }} id="docAnswer" data-grounded={res.grounded}>
          {res.answer && <p className="ink">{res.answer}</p>}
          {res.note && <p className="small muted">{res.note}</p>}
          {res.quotes.map((qt) => (
            <Excerpt key={qt.start} quote={qt.text} prefix={res.grounded ? '근거 원문' : '관련 원문'} tr={{ docId, docType }} />
          ))}
          {res.grounded && <p className="small muted">답의 근거가 된 문장을 원문에서 확인했어요. 그래도 중요한 결정은 원문과 전문가에게 확인하세요.</p>}
        </div>
      )}
    </div>
  )
}
