import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errMessage, type Card, type CourseOut, type LearnHome, type SessionOut, type SessionReq, type WordOfDay } from '../api/client'
import { AppbarActions } from '../components/AppbarActions'
import { TermsNav } from '../components/TermsNav'
import { ErrorBox, LoadingDots } from '../components/Card'
import { Flashcard } from '../components/Flashcard'
import { BackIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { Sheet } from '../components/Sheet'
import { TermSheet } from '../components/TermSheet'
import { qk } from '../queryClient'
import { useStore } from '../store'

const EXAM_PASS = 8

/**
 * 학습 탭 (ADR-012): 홈(적응 지수·주간 점·오늘의 말·출근 n일차 코스·복습함·졸업 시험) → 세션(퀴즈 7종) → 결과.
 * 게이미피케이션은 연속일·진도·적응 지수까지만 — 레벨·랭킹 없음 (ADR-011 §6).
 */
export function Learn() {
  const authed = useStore((s) => !!s.tokens)
  const [session, setSession] = useState<SessionOut | null>(null)
  const qc = useQueryClient()
  const home = useQuery({ queryKey: qk.learnHome, queryFn: api.learnHome, enabled: authed })
  const start = useMutation({
    mutationFn: (body: SessionReq) => api.learnSession(body),
    onSuccess: (s) => {
      if (!s.cards.length) useStore.getState().showToast('풀 카드가 없어요 · 다른 코스를 골라 보세요')
      else setSession(s)
    },
    onError: (e) => useStore.getState().showToast(errMessage(e)),
  })
  const leave = () => {
    setSession(null)
    qc.invalidateQueries({ queryKey: qk.learnHome })
    qc.invalidateQueries({ queryKey: qk.today })
    qc.invalidateQueries({ queryKey: qk.me })
  }
  const done = home.data?.done ?? 0
  const streak = home.data?.streak ?? 0
  const goal = home.data?.goal || 5 // 서버 일일 목표 (로딩 전 표시용 기본값)
  return (
    <section className="screen active" id="learn">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          {session && (
            <button className="iconbtn back" type="button" aria-label="뒤로" onClick={leave}>
              <BackIcon />
            </button>
          )}
          <div>
            <h2>{session ? session.title : '오늘의 학습'}</h2>
            <div className="sub" id="learnSub">
              {Math.min(done, goal)}/{goal} 완료 · 연속 {streak}일
            </div>
          </div>
        </div>
        <AppbarActions />
      </div>
      {!session && <TermsNav active="learn" />}
      <div className="progress" style={{ marginBottom: 16 }} role="progressbar" aria-label="오늘 학습 진도" aria-valuenow={Math.min(done, goal)} aria-valuemin={0} aria-valuemax={goal}>
        <i id="learnProg" style={{ width: (Math.min(done, goal) / goal) * 100 + '%' }}></i>
      </div>
      <LoginGate screen="learn">
        {session ? (
          <Session session={session} onRestart={(body) => start.mutate(body)} onLeave={leave} />
        ) : (
          <>
            {home.isLoading && <LoadingDots label="학습 홈 불러오는 중" />}
            {home.isError && <ErrorBox message={errMessage(home.error)} onRetry={() => home.refetch()} />}
            {home.data && <Home h={home.data} busy={start.isPending} onStart={(body) => start.mutate(body)} />}
          </>
        )}
      </LoginGate>
    </section>
  )
}

function Home({ h, busy, onStart }: { h: LearnHome; busy: boolean; onStart: (body: SessionReq) => void }) {
  const go = useStore((s) => s.go)
  const [openCourse, setOpenCourse] = useState<CourseOut | null>(null)
  if (!h.org)
    return (
      <div className="empty">
        <p>우리 조직을 고르면 조직 말 코스가 열려요.</p>
        <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => go('onboarding-1')}>
          우리 조직 고르기
        </button>
      </div>
    )
  const todayLabel = h.due > 0 ? `오늘의 카드 풀기 · ${h.due}장` : '오늘 카드는 다 풀었어요 · 코스에서 더 배우기'
  return (
    <div className="stack">
      <div className="card" id="fitCard" aria-label="적응 지수">
        <div className="fit">
          <div className="ring" style={{ ['--p' as string]: h.fit }} role="img" aria-label={`적응 지수 ${h.fit}%`}>
            <b>{h.fit}%</b>
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="ink" style={{ fontWeight: 900, fontSize: 17 }}>
              {h.org_label} 말 적응 지수
            </div>
            <div className="small muted" style={{ marginTop: 4 }} id="fitSub">
              익힌 말 {h.mastered}/{h.total} · 학습 중 {h.learned}
            </div>
            <div className="small" style={{ marginTop: 2, color: 'var(--accent)', fontWeight: 700 }} id="fitDays">
              {h.days_left === 0
                ? '졸업! 우리 조직 말을 다 익혔어요 🎓'
                : h.days_left
                  ? `이 속도면 ${h.days_left}일 뒤 졸업`
                  : '오늘 카드를 풀면 졸업 예상일이 나와요'}
            </div>
          </div>
        </div>
        <div className="week" id="weekDots" aria-label="최근 7일 학습">
          {h.week.map((d) => (
            <div key={d.date} className={(d.done ? 'done' : '') + (d.today ? ' today' : '')} title={d.date}>
              <i aria-hidden="true"></i>
              <span>{d.day}</span>
            </div>
          ))}
        </div>
      </div>

      <button className="yellowrow" type="button" id="btnToday" disabled={busy} onClick={() => (h.due > 0 ? onStart({ mode: 'today' }) : document.getElementById('courses')?.scrollIntoView({ behavior: 'smooth' }))}>
        <span>{todayLabel}</span>
        <span aria-hidden="true">▸</span>
      </button>

      {h.word && <WordCard w={h.word} />}

      <div>
        <span className="label ko">{h.org_label} 온보딩 코스 · 출근 1일차부터</span>
        <div className="courses" id="courses" style={{ marginTop: 8 }}>
          {h.courses.map((c) => (
            <button
              key={c.code}
              className={'course' + (c.special ? ' special' : '')}
              type="button"
              disabled={busy}
              onClick={() => onStart({ mode: 'course', course: c.code, size: 8 })}
              aria-label={`${c.title} 시작`}
            >
              <span className="t">
                <span>
                  <span className="day">{c.special ? '특별' : `Day ${c.day}`}</span>
                  {c.title}
                </span>
                {c.due > 0 && <span className="tag accent">복습 {c.due}</span>}
              </span>
              <span className="progress" aria-hidden="true">
                <i style={{ width: (c.total ? (c.mastered / c.total) * 100 : 0) + '%' }}></i>
              </span>
              <span className="small muted">
                {c.topic} · {c.mastered}/{c.total} 익힘{c.learned ? ` · 학습 중 ${c.learned}` : ''}
                {' · '}
                <span
                  className="linkbtn"
                  style={{ minHeight: 0, padding: 0 }}
                  role="button"
                  tabIndex={0}
                  onClick={(e) => {
                    e.stopPropagation()
                    setOpenCourse(c)
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      e.stopPropagation()
                      setOpenCourse(c)
                    }
                  }}
                >
                  표현 보기
                </span>
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="list">
        <button className="item" type="button" id="btnReview" disabled={busy || h.review_count === 0} onClick={() => onStart({ mode: 'review', size: 10 })}>
          <span>틀린 카드 다시 보기</span>
          <span className="v">{h.review_count ? `${h.review_count}장 ›` : '아직 없어요'}</span>
        </button>
        <button className="item" type="button" id="btnExam" disabled={busy || !h.exam_ready} onClick={() => onStart({ mode: 'exam' })}>
          <span>졸업 시험</span>
          <span className="v">{h.exam_ready ? '10문 · 8개 이상 합격 ›' : '적응 지수 30%부터 열려요'}</span>
        </button>
      </div>
      {openCourse && <CourseSheet course={openCourse} onClose={() => setOpenCourse(null)} />}
    </div>
  )
}

function WordCard({ w }: { w: WordOfDay }) {
  const s = useStore()
  const qc = useQueryClient()
  const used = useMutation({
    mutationFn: () => api.learnUsed(w.term_id),
    onSuccess: (r) => {
      s.showToast(r.already ? '오늘 이미 체크했어요' : '미션 완료! 오늘 학습 +1 · 연속 ' + r.streak + '일')
      // 홈은 다시 읽지 않고 제자리에서 갱신 (버튼이 깜빡이지 않게) — 진도·연속일은 서버 값
      qc.setQueryData<LearnHome>(qk.learnHome, (old) => (old && old.word ? { ...old, done: r.done, streak: r.streak, word: { ...old.word, used_today: true } } : old))
      qc.invalidateQueries({ queryKey: qk.today })
      qc.invalidateQueries({ queryKey: qk.me })
    },
    onError: (e) => s.showToast(errMessage(e)),
  })
  return (
    <div className="card result" id="wordOfDay">
      <span className="label ko">오늘의 말 · {w.label}</span>
      <div className="quote" style={{ marginTop: 6 }}>
        {w.surface}
      </div>
      <div className="out" style={{ fontSize: 17 }}>
        {w.meaning}
      </div>
      <div className="meta">
        {w.example && (
          <div>
            <b>이렇게 써요:</b> “{w.example}”{w.situation ? ` — ${w.situation}` : ''}
          </div>
        )}
        {w.nuance && (
          <div>
            <b>어감:</b> {w.nuance}
          </div>
        )}
        {w.others.length > 0 && (
          <div>
            <b>다른 데서는:</b> {w.others.map((o) => `${o.label}에서는 ‘${o.meaning}’`).join(' · ')}
          </div>
        )}
      </div>
      <div className="actions">
        <button
          className="btn soft"
          type="button"
          onClick={() => {
            s.setDictQuery(w.surface)
            s.setDictGroup('')
            s.go('dictionary')
          }}
        >
          사전에서 보기
        </button>
        <button className={'btn ' + (w.used_today ? 'teal' : 'primary')} type="button" id="btnUsed" disabled={w.used_today || used.isPending} onClick={() => used.mutate()}>
          {w.used_today ? '오늘 써 봤어요 ✓' : '오늘 이 말 써 봤어요'}
        </button>
      </div>
      {!w.used_today && (
        <p className="small muted" style={{ marginTop: 8 }}>
          미션: 오늘 회의나 메신저에서 한 번 써 보고 체크하세요. 오늘 학습 1장으로 쳐 드려요.
        </p>
      )}
    </div>
  )
}

function CourseSheet({ course, onClose }: { course: CourseOut; onClose: () => void }) {
  const q = useQuery({ queryKey: qk.learnCourse(course.code), queryFn: () => api.learnCourse(course.code) })
  const [open, setOpen] = useState<{ id: number; title: string } | null>(null)
  const STATUS = { new: ['새 말', ''], learning: ['학습 중', 'accent'], mastered: ['익힘', 'teal'] } as const
  return (
    <Sheet title={course.title} onClose={onClose} id="courseSheet">
      <p className="small muted" style={{ margin: '0 0 10px' }}>
        {course.topic} · {course.total}개 표현 · 익힌 말 {course.mastered}개
      </p>
      {q.isLoading && <LoadingDots label="표현 불러오는 중" />}
      {q.isError && <ErrorBox message={errMessage(q.error)} onRetry={() => q.refetch()} />}
      {q.data && (
        <div className="list" aria-label="코스 표현">
          {q.data.terms.map((t) => (
            <button className="item" type="button" key={t.term_id} onClick={() => setOpen({ id: t.term_id, title: t.surface })}>
              <span style={{ minWidth: 0 }}>
                <span className="ink" style={{ fontWeight: 800 }}>
                  {t.surface}
                </span>
                <span className="small muted" style={{ display: 'block' }}>
                  {t.meaning}
                </span>
              </span>
              <span className={'tag ' + STATUS[t.status][1]}>{STATUS[t.status][0]}</span>
            </button>
          ))}
        </div>
      )}
      {open && <TermSheet termId={open.id} title={open.title} onClose={() => setOpen(null)} />}
    </Sheet>
  )
}

function Session({ session, onRestart, onLeave }: { session: SessionOut; onRestart: (body: SessionReq) => void; onLeave: () => void }) {
  const qc = useQueryClient()
  const showToast = useStore((s) => s.showToast)
  const [idx, setIdx] = useState(0)
  const [delta, setDelta] = useState<Record<number, number>>({})
  const [firstTry, setFirstTry] = useState<Record<number, boolean>>({})
  const [finished, setFinished] = useState(false)
  const cards = session.cards
  const card: Card | undefined = cards[idx]
  const correct = Object.values(firstTry).filter(Boolean).length

  const answer = async (c: Card, ok: boolean) => {
    setFirstTry((f) => (c.id in f ? f : { ...f, [c.id]: ok }))
    try {
      const r = await api.review(c.id, ok)
      setDelta((d) => ({ ...d, [c.id]: r.score_delta }))
      qc.setQueryData<LearnHome>(qk.learnHome, (old) => (old ? { ...old, done: r.done, streak: r.streak } : old))
      qc.invalidateQueries({ queryKey: qk.me })
    } catch (e) {
      showToast(errMessage(e))
    }
  }

  if (finished || !card) {
    const n = cards.length
    const exam = session.mode === 'exam'
    const pass = exam && correct >= EXAM_PASS
    const body: SessionReq = session.mode === 'course' ? { mode: 'course', course: session.course ?? undefined, size: 8 } : { mode: session.mode as SessionReq['mode'] }
    return (
      <div className="card pop" style={{ textAlign: 'center' }} id="sessionDone">
        <p className="ink" style={{ fontWeight: 900, fontSize: 20 }}>
          {exam ? (pass ? '합격! 졸업장 획득 🎓' : '아쉽게 불합격') : `${session.title} 한 바퀴 끝!`}
        </p>
        <p className="ink" style={{ marginTop: 6, fontSize: 16 }}>
          한 번에 맞힌 카드 <b>{correct}</b>/{n}
        </p>
        <p className="small muted" style={{ marginTop: 6 }}>
          {exam ? (pass ? '우리 조직 말, 이제 맥락까지 아는 사람이에요' : `${EXAM_PASS}개 이상이면 합격 · 틀린 카드는 복습함에 들어갔어요`) : '틀린 카드는 내일 다시 나와요 · 다음 바퀴엔 새 표현과 새 퀴즈가 섞여요'}
        </p>
        <div className="actions" style={{ marginTop: 12 }}>
          <button className="btn" type="button" onClick={onLeave}>
            학습 홈으로
          </button>
          <button
            className="btn primary"
            type="button"
            id="btnAgain"
            onClick={() => {
              setIdx(0)
              setDelta({})
              setFirstTry({})
              setFinished(false)
              onRestart(body)
            }}
          >
            {session.mode === 'course' ? '다음 바퀴' : '한 번 더'}
          </button>
        </div>
      </div>
    )
  }

  return (
    <>
      <div className="sessionbar">
        <span id="sessionProg">
          {idx + 1}/{cards.length}
        </span>
        <span>{session.mode === 'exam' ? `${EXAM_PASS}개 이상 합격` : session.mode === 'review' ? '틀렸던 카드' : '맞힌 카드는 간격을 두고 다시 나와요'}</span>
      </div>
      <Flashcard
        card={card}
        scoreDelta={delta[card.id]}
        onAnswer={(ok) => answer(card, ok)}
        nextLabel={idx + 1 >= cards.length ? '결과 보기' : '다음 카드'}
        onNext={() => {
          if (idx + 1 >= cards.length) {
            const st = qc.getQueryData<LearnHome>(qk.learnHome)
            if (st && st.done >= st.goal) showToast(`오늘 학습 완료! 연속 ${st.streak}일째`)
            setFinished(true)
          } else setIdx(idx + 1)
        }}
      />
    </>
  )
}
