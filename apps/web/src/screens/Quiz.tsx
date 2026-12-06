import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiFail, errMessage, type QuizResult } from '../api/client'
import { ErrorBox, LoadingDots } from '../components/Card'
import { BackIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { labelOf, shortLabel } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore } from '../store'

/** 집단 인증 퀴즈: GET /api/me/quiz?group= → 5문항(보기 4) → POST /api/me/quiz → 통과면 Lv1 */
export function Quiz() {
  const go = useStore((s) => s.go)
  const group = useStore((s) => s.quizGroup)
  const groups = useStore((s) => s.groups)
  return (
    <section className="screen active" id="quiz">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => go('mypage')}>
            <BackIcon />
          </button>
          <div>
            <h2>인증 퀴즈</h2>
            <div className="sub">{group ? `${shortLabel(labelOf(groups, group))} 네이티브 인증` : ''}</div>
          </div>
        </div>
      </div>
      <LoginGate screen="quiz">{group ? <QuizBody group={group} key={group} /> : <div className="empty">인증할 집단을 마이페이지에서 골라 주세요.</div>}</LoginGate>
    </section>
  )
}

function QuizBody({ group }: { group: string }) {
  const qc = useQueryClient()
  const go = useStore((s) => s.go)
  // 퀴즈 토큰은 일회용 → 캐시에 남기지 않는다 (화면을 떠나면 버림)
  const q = useQuery({ queryKey: qk.quiz(group), queryFn: () => api.quiz(group), staleTime: Infinity, gcTime: 0 })
  const [i, setI] = useState(0)
  const [answers, setAnswers] = useState<{ id: number; choice: string }[]>([])
  const [result, setResult] = useState<QuizResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [stale, setStale] = useState<string | null>(null) // ALREADY_SUBMITTED·INVALID_TOKEN → 새 퀴즈 필요
  const [limited, setLimited] = useState<string | null>(null) // 429: 서버 메시지 ('하루 n번까지예요')

  const restart = async () => {
    setI(0)
    setAnswers([])
    setResult(null)
    setErr(null)
    setStale(null)
    await qc.resetQueries({ queryKey: qk.quiz(group) })
  }

  if (q.isLoading) return <LoadingDots label="퀴즈 불러오는 중" />
  if (limited) return <Limited message={limited} />
  if (q.isError && q.error instanceof ApiFail && q.error.code === 'RATE_LIMITED') return <Limited message={q.error.error.message} />
  if (q.isError) return <ErrorBox message={errMessage(q.error)} onRetry={() => q.refetch()} />
  const quiz = q.data!
  const questions = quiz.questions
  if (!questions.length) return <div className="empty">이 집단은 아직 퀴즈가 없어요.</div>
  const leftAfter = Math.max(0, quiz.attempts_left - 1)

  const submit = async (all: { id: number; choice: string }[]) => {
    setBusy(true)
    setErr(null)
    try {
      // 받은 문항마다 정확히 한 답 (서버가 토큰에 묶인 문항과 대조)
      const byId = new Map(all.map((a) => [a.id, a.choice]))
      const r = await api.submitQuiz({ group, quiz_token: quiz.quiz_token, answers: questions.map((x) => ({ id: x.id, choice: byId.get(x.id) ?? '' })) })
      setResult(r)
      qc.invalidateQueries({ queryKey: qk.me })
    } catch (e) {
      if (e instanceof ApiFail && (e.code === 'ALREADY_SUBMITTED' || e.code === 'INVALID_TOKEN')) setStale(e.error.message)
      else if (e instanceof ApiFail && e.code === 'RATE_LIMITED') setLimited(e.error.message)
      else setErr(errMessage(e))
    } finally {
      setBusy(false)
    }
  }

  if (stale)
    return (
      <div className="card" role="alert">
        <p className="ink" style={{ fontWeight: 700 }}>
          {stale}
        </p>
        <button className="btn primary full" type="button" style={{ marginTop: 12 }} onClick={restart}>
          새 퀴즈 받기
        </button>
      </div>
    )

  if (result)
    return (
      <div className="card pop" id="quizResult" style={{ textAlign: 'center' }}>
        <p className="ink" style={{ fontSize: 22, fontWeight: 900 }}>
          {result.passed ? '인증 완료!' : '아쉬워요'}
        </p>
        <p style={{ marginTop: 6 }}>
          {result.total}문항 중 {result.correct}개 정답 · 지금 Lv.{result.level}
        </p>
        <p className="small muted" style={{ marginTop: 6 }}>
          {result.passed ? '이제 이 집단에 온 질문에 답할 수 있어요.' : `${quiz.pass_mark}개 이상 맞히면 인증돼요.`}
        </p>
        {!result.passed && (
          <p className="small muted" style={{ marginTop: 4 }} id="quizLeft">
            {leftAfter > 0 ? `오늘 남은 응시 ${leftAfter}번` : '오늘은 더 풀 수 없어요 · 내일 다시 도전해 주세요'}
          </p>
        )}
        <div className="stack" style={{ marginTop: 14 }}>
          {result.passed ? (
            <button className="btn primary full" type="button" onClick={() => go('inbox')}>
              받은 질문 보러 가기
            </button>
          ) : (
            leftAfter > 0 && (
              <button className="btn primary full" type="button" onClick={restart}>
                다시 풀기
              </button>
            )
          )}
          <button className="btn full" type="button" onClick={() => go('mypage')}>
            마이페이지로
          </button>
        </div>
      </div>
    )

  const cur = questions[i]
  const choose = (choice: string) => {
    if (busy) return
    const all = [...answers.filter((a) => a.id !== cur.id), { id: cur.id, choice }]
    setAnswers(all)
    if (i + 1 < questions.length) setI(i + 1)
    else submit(all)
  }
  return (
    <>
      <p className="small muted" style={{ marginBottom: 8 }} id="quizAttempts">
        {questions.length}문항 중 {quiz.pass_mark}개 이상 맞히면 인증 · 오늘 남은 응시 {quiz.attempts_left}번
      </p>
      <div className="progress teal" style={{ marginBottom: 12 }} role="progressbar" aria-label="퀴즈 진행" aria-valuenow={i + 1} aria-valuemin={1} aria-valuemax={questions.length}>
        <i style={{ width: ((i + 1) / questions.length) * 100 + '%' }}></i>
      </div>
      <div className="flash pop" key={cur.id}>
        <span className="label ko">
          {i + 1} / {questions.length}
        </span>
        <div className="word" style={cur.term.length > 8 ? { fontSize: 28 } : undefined}>
          {cur.term}
        </div>
        <div className="q">이 말의 뜻은?</div>
        <div className="opts">
          {cur.options.map((o) => (
            <button key={o} className="opt" type="button" disabled={busy} onClick={() => choose(o)}>
              {o}
            </button>
          ))}
        </div>
        {busy && <LoadingDots label="채점 중" />}
        {err && <ErrorBox message={err} onRetry={() => submit(answers)} />}
      </div>
    </>
  )
}

/** 하루 응시 한도 (429 RATE_LIMITED) */
function Limited({ message }: { message: string }) {
  const go = useStore((s) => s.go)
  return (
    <div className="card" role="alert" id="quizLimited">
      <p className="ink" style={{ fontWeight: 700 }}>
        오늘은 더 풀 수 없어요
      </p>
      <p className="small muted" style={{ marginTop: 6 }}>
        {message} · 오늘 남은 응시 0번. 내일 다시 도전해 주세요.
      </p>
      <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => go('mypage')}>
        마이페이지로
      </button>
    </div>
  )
}
