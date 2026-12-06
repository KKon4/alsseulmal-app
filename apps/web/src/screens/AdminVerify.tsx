import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errFull, errMessage, type CandidateOut } from '../api/client'
import { ErrorBox, LoadingDots } from '../components/Card'
import { BackIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { labelOf, tagClass } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore } from '../store'

type Vote = 'use' | 'different' | 'unknown'
const VOTES: { vote: Vote; label: string }[] = [
  { vote: 'use', label: '쓴다' },
  { vote: 'different', label: '뜻 다름' },
  { vote: 'unknown', label: '모름' },
]

/** 단어 검증 (/admin/verify): 내 집단의 AI 후보에 투표 — GET /api/admin/candidates, POST …/{sense_id}/vote */
export function AdminVerify() {
  const go = useStore((s) => s.go)
  return (
    <section className="screen active" id="admin-verify">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => go('mypage')}>
            <BackIcon />
          </button>
          <div>
            <h2>단어 검증</h2>
            <div className="sub">AI 후보를 내 집단 사람이 확인해요</div>
          </div>
        </div>
      </div>
      <LoginGate screen="admin-verify">
        <CandidateList />
      </LoginGate>
    </section>
  )
}

function CandidateList() {
  const go = useStore((s) => s.go)
  const q = useQuery({ queryKey: qk.candidates, queryFn: api.candidates })
  if (q.isLoading) return <LoadingDots label="후보 불러오는 중" />
  if (q.isError) return <ErrorBox message={errMessage(q.error)} onRetry={() => q.refetch()} />
  // 인증(퀴즈 통과)한 집단의 후보만 온다
  if (!q.data?.length)
    return (
      <div className="empty">
        <p>인증한 집단의 후보가 여기에 나와요 · 마이페이지에서 인증 퀴즈</p>
        <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => go('mypage')}>
          마이페이지로
        </button>
      </div>
    )
  return (
    <div className="stack">
      {q.data.map((c) => (
        <CandidateCard key={c.sense_id} c={c} />
      ))}
    </div>
  )
}

function CandidateCard({ c }: { c: CandidateOut }) {
  const qc = useQueryClient()
  const groups = useStore((s) => s.groups)
  const showToast = useStore((s) => s.showToast)
  const [eq, setEq] = useState(c.equivalents[0]?.phrase ?? '')
  const [busy, setBusy] = useState(false)
  const vote = async (v: Vote) => {
    setBusy(true)
    try {
      const orig = c.equivalents[0]?.phrase ?? ''
      const updated = await api.vote(c.sense_id, { vote: v, equivalent: v === 'use' && eq.trim() && eq.trim() !== orig ? eq.trim() : null })
      qc.setQueryData<CandidateOut[]>(qk.candidates, (old) => old?.map((x) => (x.sense_id === c.sense_id ? updated : x)))
      showToast('투표했어요')
    } catch (e) {
      showToast(errFull(e)) // 403: '… 인증 회원만 검증할 수 있어요 · 마이페이지에서 인증 퀴즈를 풀어 주세요'
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="card" data-sense={c.sense_id}>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <span className="ink" style={{ fontSize: 18, fontWeight: 900 }}>
          {c.term}
        </span>
        <span className={'tag ' + tagClass(groups, c.group)}>{labelOf(groups, c.group)}</span>
      </div>
      <p style={{ marginTop: 6 }}>{c.meaning}</p>
      {c.equivalents.length > 1 && (
        <div className="accbody">
          {c.equivalents.slice(1).map((e, i) => (
            <div className="kv" key={i}>
              <b>{labelOf(groups, e.group)}</b>
              <span>{e.phrase}</span>
            </div>
          ))}
        </div>
      )}
      <label className="field" style={{ marginTop: 10 }}>
        <span className="label ko">대응 표현{c.equivalents[0] ? ` (${labelOf(groups, c.equivalents[0].group)})` : ''}</span>
        <input type="text" value={eq} onChange={(e) => setEq(e.target.value)} placeholder="상대 집단이 실제로 쓰는 말" />
      </label>
      <div className="votes" style={{ marginTop: 10 }} role="group" aria-label="투표">
        {VOTES.map((v) => (
          <button key={v.vote} className={'btn' + (c.my_vote === v.vote ? ' teal' : '')} type="button" aria-pressed={c.my_vote === v.vote} disabled={busy} onClick={() => vote(v.vote)}>
            {v.label}
          </button>
        ))}
      </div>
      <p className="small muted" style={{ marginTop: 8 }}>
        쓴다 {c.votes.use} · 뜻 다름 {c.votes.different} · 모름 {c.votes.unknown}
        {c.my_vote ? ` · 내 투표: ${VOTES.find((v) => v.vote === c.my_vote)?.label ?? c.my_vote}` : ''}
      </p>
    </div>
  )
}
