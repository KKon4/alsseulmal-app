import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiFail, errFull, errMessage, type AnswerOut, type QuestionOut } from '../api/client'
import { ErrorBox, LoadingDots } from '../components/Card'
import { BackIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { labelOf, nativeLabel, shortLabel } from '../lib/labels'
import { timing } from '../lib/timing'
import { qk } from '../queryClient'
import { useStore } from '../store'

const REPORT_REASONS = ['뜻이 틀려요', '부적절한 표현', '광고·도배']

/** 답변 화면: GET /api/community/questions/{id} — AI 잠정 답변 + 인증 회원 답변 + 채택 / 답변 작성 */
export function Answer() {
  const go = useStore((s) => s.go)
  const id = useStore((s) => s.questionId)
  return (
    <section className="screen active" id="community-answer">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => go('inbox')}>
            <BackIcon />
          </button>
          <h2>답변</h2>
        </div>
        <span className="tag">익명</span>
      </div>
      <LoginGate screen="community-answer">
        {id === null ? (
          <div className="empty">
            <p>열린 질문이 없어요.</p>
            <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => go('inbox')}>
              질문함 보기
            </button>
          </div>
        ) : (
          <AnswerBody id={id} />
        )}
      </LoginGate>
    </section>
  )
}

function AnswerBody({ id }: { id: number }) {
  const groups = useStore((s) => s.groups)
  const q = useQuery({
    queryKey: qk.question(id),
    queryFn: () => api.question(id),
    // 답변이 오기 전에는 주기적으로 다시 확인
    refetchInterval: (query) => {
      const d = query.state.data as QuestionOut | undefined
      return d && d.is_mine && !(d.answers ?? []).length ? timing.answerRefetchMs : false
    },
  })
  if (q.isLoading) return <LoadingDots label="질문 불러오는 중" />
  if (q.isError) return <ErrorBox message={errMessage(q.error)} onRetry={() => q.refetch()} />
  const d = q.data!
  const answers = d.answers ?? []
  const groupLabel = shortLabel(labelOf(groups, d.target_group))
  const adoptedAny = answers.some((a) => a.adopted)
  return (
    <div className="stack">
      <div className="card qcard">
        <span className="label ko">{d.is_mine ? '내 질문' : '받은 질문'}</span>
        <div className="q" id="answerQ" style={{ marginTop: 6 }}>
          {d.text}
        </div>
        <div className="row" style={{ gap: 6, marginTop: 8 }}>
          <span className="tag">받는 집단: {groupLabel}</span>
          <span className="tag">{statusText(d.status)}</span>
        </div>
      </div>
      {d.in_dictionary && (
        <div className="card ans pop" id="inDict">
          <span className="label ko">사전에 있어요</span>
          <p className="ink" style={{ marginTop: 6, fontWeight: 700 }}>
            {d.in_dictionary.term} — {d.in_dictionary.meaning}
          </p>
        </div>
      )}
      {d.ai_answer && (
        <div className="card ai pop" id="aiAnswer">
          <span className="label ko">
            AI 잠정 답변 <span className="conf muted">· 확신도 {d.ai_answer.label}</span>
          </span>
          {d.ai_answer.known ? (
            <>
              <p style={{ marginTop: 8, color: 'var(--ink)' }}>
                {d.term ? `‘${d.term}’ ≈ ` : ''}
                {d.ai_answer.meaning}
              </p>
              {d.ai_answer.origin && <p className="small muted" style={{ marginTop: 6 }}>유래: {d.ai_answer.origin}</p>}
              {d.ai_answer.as_my_group && <p className="small muted" style={{ marginTop: 4 }}>내 말로는: {d.ai_answer.as_my_group}</p>}
            </>
          ) : (
            <p style={{ marginTop: 8, color: 'var(--ink)' }}>AI도 잘 모르는 말이에요. 인증 회원의 답을 기다려 주세요.</p>
          )}
        </div>
      )}
      {answers.map((a) => (
        <AnswerCard key={a.id} a={a} q={d} adoptedAny={adoptedAny} />
      ))}
      {d.is_mine && !answers.length && (
        <div className="waiting" id="waiting">
          <span className="loadingdots">
            <i></i>
            <i></i>
            <i></i>
          </span>
          <span>인증 회원이 확인 중…</span>
        </div>
      )}
      {!d.is_mine && !answers.some((a) => a.is_mine) && (d.status === 'adopted' || d.status === 'closed' ? (
        <div className="empty">이미 채택이 끝난 질문이에요.</div>
      ) : (
        <AnswerForm qid={d.id} group={d.target_group} />
      ))}
    </div>
  )
}

function statusText(s: string): string {
  return ({ open: '답변 기다리는 중', answered: '답변 도착', adopted: '채택됨', closed: '닫힘' } as Record<string, string>)[s] ?? s
}

function AnswerCard({ a, q, adoptedAny }: { a: AnswerOut; q: QuestionOut; adoptedAny: boolean }) {
  const qc = useQueryClient()
  const groups = useStore((s) => s.groups)
  const showToast = useStore((s) => s.showToast)
  const go = useStore((s) => s.go)
  const setDictQuery = useStore((s) => s.setDictQuery)
  const [busy, setBusy] = useState(false)
  const [reporting, setReporting] = useState(false)
  const initial = (a.answerer.nickname || '?').slice(0, 1)
  // 신고 자격은 서버가 계산한 값만 본다 (질문자·그 집단 인증 회원·팀, 남의 답, 아직 신고 전 — ADR-006)
  const canReport = a.can_report

  const adopt = async (msg: string) => {
    setBusy(true)
    try {
      const r = await api.adopt(a.id)
      qc.setQueryData<QuestionOut>(qk.question(q.id), (old) =>
        old ? { ...old, status: 'adopted', answers: (old.answers ?? []).map((x) => (x.id === a.id ? r.answer : { ...x, can_adopt: false })) } : old,
      )
      qc.invalidateQueries({ queryKey: ['dict'] })
      qc.invalidateQueries({ queryKey: ['community', 'list'] })
      showToast(`${msg}${r.reward ? ` · 보상 +${r.reward}` : ''}`)
    } catch (e) {
      showToast(errMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const report = async (reason: string) => {
    setReporting(false)
    try {
      await api.report(a.id, reason)
      qc.setQueryData<QuestionOut>(qk.question(q.id), (old) =>
        old ? { ...old, answers: (old.answers ?? []).map((x) => (x.id === a.id ? { ...x, can_report: false } : x)) } : old,
      )
      showToast('신고했어요. 검토 후 반영돼요')
    } catch (e) {
      showToast(errFull(e))
    }
  }

  return (
    <div className="card ans pop" data-answer={a.id}>
      <div className="who">
        <div className="avatar">{initial}</div>
        <div style={{ minWidth: 0 }}>
          <div className="name">{nativeLabel(groups, q.target_group, a.answerer.level)}</div>
          <div className="row" style={{ gap: 4, marginTop: 2 }}>
            {a.answerer.certified && <span className="tag teal">검증됨</span>}
            {a.answerer.team && <span className="tag">팀 계정</span>}
            {!a.answerer.certified && !a.answerer.team && <span className="tag">인증 전</span>}
            {a.adopted && <span className="tag yellow">채택됨</span>}
            {a.is_mine && <span className="tag">내 답변</span>}
          </div>
        </div>
      </div>
      <p className="txt">{a.text}</p>
      {a.can_adopt && !a.adopted && !adoptedAny && (
        <div className="actions">
          <button className="btn teal" type="button" id="btnAdopt" disabled={busy} onClick={() => adopt('채택했어요 · 사전에 반영됩니다')}>
            채택 (+보상)
          </button>
          <button className="btn" type="button" id="btnAddDict" disabled={busy} onClick={() => adopt('사전에 추가했어요')}>
            사전에 추가
          </button>
        </div>
      )}
      {a.adopted && q.term && (
        <button
          className="btn ghost full"
          type="button"
          style={{ marginTop: 10 }}
          onClick={() => {
            setDictQuery(q.term ?? '')
            go('dictionary')
          }}
        >
          사전에서 보기
        </button>
      )}
      {canReport && (
        <div style={{ marginTop: 8 }}>
          {!reporting ? (
            <button className="linkbtn" type="button" onClick={() => setReporting(true)}>
              신고
            </button>
          ) : (
            <div className="row reasons" role="group" aria-label="신고 사유">
              {REPORT_REASONS.map((r) => (
                <button key={r} className="chip" type="button" onClick={() => report(r)}>
                  {r}
                </button>
              ))}
              <button className="linkbtn" type="button" onClick={() => setReporting(false)}>
                취소
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

/** 답변 작성 (받은 질문): 대상 집단 Lv≥1이어야 — 아니면 인증 퀴즈로 */
function AnswerForm({ qid, group }: { qid: number; group: string }) {
  const qc = useQueryClient()
  const showToast = useStore((s) => s.showToast)
  const openQuiz = useStore((s) => s.openQuiz)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [notEligible, setNotEligible] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const send = async () => {
    if (!text.trim()) {
      setErr('답변을 먼저 적어 주세요')
      return
    }
    setBusy(true)
    setErr(null)
    try {
      const a = await api.answer(qid, text.trim())
      qc.setQueryData<QuestionOut>(qk.question(qid), (old) => (old ? { ...old, answers: [...(old.answers ?? []), a] } : old))
      qc.invalidateQueries({ queryKey: ['community', 'list'] })
      setText('')
      showToast('답변을 보냈어요')
    } catch (e) {
      if (e instanceof ApiFail && e.code === 'NOT_ELIGIBLE_ANSWERER') setNotEligible(e.error.message)
      else {
        setErr(errFull(e))
        // 그사이 채택이 끝났으면(409 QUESTION_CLOSED) 질문을 새로 받아 폼을 닫는다
        if (e instanceof ApiFail && e.code === 'QUESTION_CLOSED') qc.invalidateQueries({ queryKey: qk.question(qid) })
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="card">
      <span className="label ko">내 답변</span>
      <textarea rows={3} maxLength={500} style={{ marginTop: 8 }} aria-label="답변 내용" value={text} onChange={(e) => setText(e.target.value)} />
      {err && (
        <p className="small" role="alert" style={{ color: 'var(--danger)', fontWeight: 700, marginTop: 6 }}>
          {err}
        </p>
      )}
      {notEligible ? (
        <div role="alert" style={{ marginTop: 8 }}>
          <p className="small" style={{ color: 'var(--danger)', fontWeight: 700 }}>
            {notEligible}
          </p>
          <button className="btn teal full" type="button" style={{ marginTop: 8 }} onClick={() => openQuiz(group)}>
            인증 퀴즈 풀기
          </button>
        </div>
      ) : (
        <button className="btn primary full" type="button" style={{ marginTop: 10 }} disabled={busy} onClick={send}>
          {busy ? '보내는 중…' : '답변 보내기'}
        </button>
      )}
    </div>
  )
}
