import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, errMessage, type Term } from '../api/client'
import { AppbarActions } from '../components/AppbarActions'
import { TermsNav } from '../components/TermsNav'
import { ErrorBox, LoadingDots } from '../components/Card'
import { SearchIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { TermSheet } from '../components/TermSheet'
import { features } from '../lib/features'
import { labelOf, orgOf, tagClass } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore } from '../store'

export function Dictionary() {
  const go = useStore((s) => s.go)
  const authed = useStore((s) => !!s.tokens)
  return (
    <section className="screen active" id="dictionary">
      {!authed && (
        <div className="appbar">
          <h2>우리 조직 말 사전</h2>
          <AppbarActions />
        </div>
      )}
      <LoginGate screen="dictionary">
        <DictionaryBody />
      </LoginGate>
      <div className="sticky">
        {features.community ? (
          <button className="btn primary full" type="button" data-go="community-ask" onClick={() => go('community-ask')}>
            모르는 말 질문하기
          </button>
        ) : (
          <button className="btn primary full" type="button" data-go="lookup" onClick={() => go('lookup')}>
            모르는 말 찾기
          </button>
        )}
      </div>
    </section>
  )
}

function useDebounced<T>(v: T, ms: number): T {
  const [d, setD] = useState(v)
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms)
    return () => clearTimeout(t)
  }, [v, ms])
  return d
}

function DictionaryBody() {
  const groups = useStore((s) => s.groups)
  const me = useStore((s) => s.me)
  const q = useStore((s) => s.dictQuery)
  const setQ = useStore((s) => s.setDictQuery)
  const safe = useStore((s) => s.hideExplicit)
  const dictGroup = useStore((s) => s.dictGroup)
  const setDictGroup = useStore((s) => s.setDictGroup)
  const [group, setGroup] = useState(dictGroup ?? orgOf(me)) // ADR-011: 기본 필터 = 우리 조직 (찾기에서 오면 전체)
  useEffect(() => {
    if (dictGroup !== null) setDictGroup(null) // 한 번 쓰고 비운다
  }, [dictGroup, setDictGroup])
  const [open, setOpen] = useState<Term | null>(null)
  const dq = useDebounced(q.trim(), 250)
  // 검색어를 바꾸는 동안 이전 목록을 유지 (깜빡임 방지)
  const list = useQuery({ queryKey: qk.dict(dq, group, safe), queryFn: () => api.dict(dq, group, safe), placeholderData: (prev) => prev })
  const terms = list.data
  const verified = terms?.filter((t) => t.status !== 'ai_candidate').length ?? 0
  const filters = groups.filter((g) => g.axis !== 'lang')

  return (
    <>
      <div className="appbar">
        <div>
          <h2>우리 조직 말 사전</h2>
          <div className="sub">
            검증된 말 <b id="dictCount">{verified}</b>개
          </div>
        </div>
        <AppbarActions />
      </div>
      <TermsNav active="dictionary" />
      <div className="search">
        <SearchIcon />
        <input type="search" id="dictSearch" placeholder="말 검색 (예: 스파이크)" aria-label="사전 검색" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="chips hscroll" role="radiogroup" aria-label="집단 필터" id="dictFilter">
        <button className={'chip' + (group === '' ? ' on' : '')} type="button" role="radio" aria-checked={group === ''} onClick={() => setGroup('')}>
          전체
        </button>
        {filters.map((g) => (
          <button
            key={g.code}
            className={'chip' + (group === g.code ? ' on' : '')}
            type="button"
            role="radio"
            aria-checked={group === g.code}
            onClick={() => setGroup(g.code)}
          >
            {g.label}
          </button>
        ))}
      </div>
      <div className="terms" id="terms">
        {list.isError && <ErrorBox message={errMessage(list.error)} onRetry={() => list.refetch()} />}
        {list.isLoading && <LoadingDots label="사전 불러오는 중" />}
        {terms && !terms.length && (
          <div className="empty">
            <p>{features.community ? '아직 없는 말이에요. 아래에서 질문해 보세요.' : group ? `${labelOf(groups, group)} 사전엔 아직 없는 말이에요.` : '아직 없는 말이에요. 찾기에서 검색하면 AI가 조사해요.'}</p>
            {group && (
              <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => setGroup('')}>
                전체 집단에서 보기
              </button>
            )}
          </div>
        )}
        {terms?.map((t) => {
          const mine = t.status === 'ai_candidate'
          return (
            <button
              className={'term' + (mine ? ' new' : '')}
              type="button"
              key={t.term_id + ':' + t.group}
              onClick={() => setOpen(t)}
              aria-label={`${t.term} 자세히 보기`}
            >
              <div className="body">
                <div className="t">{t.term}</div>
                <div className="m">{t.meaning}</div>
              </div>
              <div className="row" style={{ gap: 4, justifyContent: 'flex-end', flexDirection: 'column', alignItems: 'flex-end' }}>
                {mine && <span className="tag teal">내 저장</span>}
                <span className={'tag ' + tagClass(groups, t.group)}>{labelOf(groups, t.group)}</span>
              </div>
            </button>
          )
        })}
      </div>
      {open && <TermSheet termId={open.term_id} title={open.term} onClose={() => setOpen(null)} />}
    </>
  )
}
