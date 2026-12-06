import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errMessage } from '../api/client'
import { ChipsSingle } from '../components/Chip'
import { GroupsGate } from '../components/GroupsGate'
import { BackIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { groupByCode } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore } from '../store'

/** 커뮤니티에 묻기: POST /api/community/questions {text, target_group_id, anonymous:true} → 답변 화면 */
export function Ask() {
  const go = useStore((s) => s.go)
  return (
    <section className="screen active" id="community-ask">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => go('dictionary')}>
            <BackIcon />
          </button>
          <h2>커뮤니티에 묻기</h2>
        </div>
      </div>
      <LoginGate screen="community-ask">
        <GroupsGate>
          <AskBody />
        </GroupsGate>
      </LoginGate>
    </section>
  )
}

function AskBody() {
  const qc = useQueryClient()
  const s = useStore()
  const { groups, askDraft, setAskDraft, askTarget, setAskTarget, you } = s
  const [q, setQ] = useState(askDraft)
  const [sending, setSending] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  // 받을 집단: 기본은 알아듣고 싶은 상대 세대
  const target = askTarget || you.gen
  const options = groups.filter((g) => g.axis === 'gen' || g.axis === 'org').map((g) => ({ code: g.code, label: g.label }))

  const send = async () => {
    const text = q.trim()
    if (!text) {
      setErr('질문을 먼저 적어 주세요')
      return
    }
    const g = groupByCode(groups, target)
    if (!g) {
      setErr('받을 집단을 골라 주세요')
      return
    }
    setSending(true)
    setErr(null)
    try {
      setAskDraft(text)
      const created = await api.ask(text, g.id)
      qc.setQueryData(qk.question(created.id), created)
      qc.invalidateQueries({ queryKey: ['community', 'list'] })
      s.openQuestion(created.id)
    } catch (e) {
      setErr(errMessage(e))
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="stack">
      <div className="card">
        <span className="label ko">질문</span>
        <textarea id="askText" rows={3} maxLength={200} style={{ marginTop: 8 }} aria-label="질문 내용" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card">
        <span className="small ink" style={{ fontWeight: 700 }}>
          받을 집단
        </span>
        <div style={{ marginTop: 10 }}>
          <ChipsSingle name="ask-target" options={options} value={target} onChange={setAskTarget} />
        </div>
        <div className="divider" style={{ margin: '12px 0' }}></div>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <span className="small ink" style={{ fontWeight: 700 }} id="lblAnon">
            익명으로 질문
          </span>
          {/* 명세 5장: anonymous는 항상 true */}
          <button className="switch" type="button" role="switch" aria-checked={true} aria-labelledby="lblAnon" aria-disabled="true" title="질문은 항상 익명이에요"></button>
        </div>
      </div>
      <p className="small muted">이름·대화 원문은 보내지 않아요. 문장 한 줄만 공유됩니다.</p>
      <p className="small muted">AI가 먼저 잠정 답을 드리고, 인증된 멤버가 확인하면 사전에 올라가요.</p>
      {err && (
        <p className="small" role="alert" style={{ color: 'var(--danger)', fontWeight: 700 }}>
          {err}
        </p>
      )}
      <button className="btn primary full" type="button" id="btnAsk" disabled={sending} onClick={send}>
        {sending ? 'AI가 먼저 살펴보는 중…' : '질문 보내기'}
      </button>
      <button className="btn ghost full" type="button" onClick={() => s.go('inbox')}>
        내 질문함 보기
      </button>
    </div>
  )
}
