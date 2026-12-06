import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errMessage } from '../api/client'
import { ErrorBox, LoadingDots } from '../components/Card'
import { BackIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { labelOf, shortLabel } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore } from '../store'

type Scope = 'mine' | 'inbox' | 'open'
const TABS: { scope: Scope; label: string; empty: string }[] = [
  { scope: 'mine', label: '내 질문', empty: '아직 보낸 질문이 없어요.' },
  { scope: 'inbox', label: '받은 질문', empty: '나에게 온 질문이 없어요. 인증 퀴즈를 풀면 질문을 받을 수 있어요.' },
  { scope: 'open', label: '열린 질문', empty: '답을 기다리는 질문이 없어요.' },
]

/** 질문함: GET /api/community/questions?scope=mine|inbox|open */
export function Inbox() {
  const go = useStore((s) => s.go)
  const [scope, setScope] = useState<Scope>('mine')
  return (
    <section className="screen active" id="inbox">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => go('mypage')}>
            <BackIcon />
          </button>
          <h2>질문함</h2>
        </div>
      </div>
      <LoginGate screen="inbox">
        <div className="modes" role="tablist" aria-label="질문 목록" style={{ marginTop: 0 }}>
          {TABS.map((t) => (
            <button key={t.scope} type="button" role="tab" aria-selected={scope === t.scope} className={scope === t.scope ? 'on' : ''} onClick={() => setScope(t.scope)}>
              {t.label}
            </button>
          ))}
        </div>
        <QuestionList scope={scope} />
        <button className="btn primary full" type="button" style={{ marginTop: 16 }} onClick={() => go('community-ask')}>
          모르는 말 질문하기
        </button>
      </LoginGate>
    </section>
  )
}

function QuestionList({ scope }: { scope: Scope }) {
  const groups = useStore((s) => s.groups)
  const openQuestion = useStore((s) => s.openQuestion)
  const q = useQuery({ queryKey: qk.questions(scope), queryFn: () => api.questions(scope) })
  const tab = TABS.find((t) => t.scope === scope)!
  if (q.isLoading) return <LoadingDots label="질문 불러오는 중" />
  if (q.isError) return <ErrorBox message={errMessage(q.error)} onRetry={() => q.refetch()} />
  if (!q.data?.length) return <div className="empty">{tab.empty}</div>
  return (
    <div className="terms" style={{ paddingBottom: 0 }} role="tabpanel" aria-label={tab.label}>
      {q.data.map((it) => (
        <button className="term" type="button" key={it.id} onClick={() => openQuestion(it.id)}>
          <div className="body">
            <div className="t" style={{ fontSize: 16 }}>
              {it.text}
            </div>
            <div className="m">
              {shortLabel(labelOf(groups, it.target_group))} · 답변 {it.answers}개 · {new Date(it.created_at).toLocaleDateString('ko-KR')}
            </div>
          </div>
          <span className={'tag' + (it.status === 'adopted' ? ' teal' : it.answers ? ' yellow' : '')}>
            {it.status === 'adopted' ? '채택됨' : it.answers ? '답변 도착' : '대기 중'}
          </span>
        </button>
      ))}
    </div>
  )
}
