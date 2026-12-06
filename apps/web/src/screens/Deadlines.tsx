import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { api, errMessage, type DeadlineOut, type Segment } from '../api/client'
import { AddDocButton } from '../components/AddDocButton'
import { AppbarActions } from '../components/AppbarActions'
import { ErrorBox, LoadingDots } from '../components/Card'
import { DeadlineCard } from '../components/DeadlineCard'
import { LoginGate } from '../components/LoginGate'
import { Mascot } from '../components/Mascot'
import { NotificationPreview } from '../components/NotificationPreview'
import { handleAlertAction } from '../lib/desktop'
import { mergeDeadlineQuotes } from '../lib/docCache'
import { dueText, SEGMENTS, track } from '../lib/docs'
import { downloadIcs } from '../lib/ics'
import { deadlineActions, osPermission, showDeadlineNotification } from '../lib/osNotify'
import { useMe } from '../lib/useMe'
import { qk } from '../queryClient'
import { useStore } from '../store'

/**
 * 기한 탭 (R3, 보고서 그림 6) — 집 계약 서류는 '기한 카드'(이번 주), 일·사업 서류는 '기한 달력'(이번 달 + 시즌).
 *  띠: 처리할 기한 수(= 배지) · 다음 기한 3건만 위에 · 나머지와 완료는 접는다 · 아래에 기기 알림 미리보기.
 *  카드마다 날짜의 출처(원문 발췌·근거·확신도 / 확인 필요 / 전문가 확인 필요)가 붙는다.
 *  남은 기한은 캘린더 파일(.ics)로 내보낼 수 있다 — 이 기기에서 만들고 원문은 넣지 않는다 (유저테스트 2026-11-28, R6).
 */
export function Deadlines() {
  return (
    <section className="screen active" id="deadlines">
      <LoginGate screen="deadlines">
        <Body />
      </LoginGate>
    </section>
  )
}

function Body() {
  const s = useStore()
  const qc = useQueryClient()
  const me = useMe().data
  const q = useQuery({ queryKey: qk.deadlines, queryFn: api.deadlines, refetchOnWindowFocus: true })
  const [more, setMore] = useState(false)
  const [doneOpen, setDoneOpen] = useState(false)
  const h = q.data
  const focus = s.focusDeadline
  const next = useMemo(() => mergeDeadlineQuotes(h?.next ?? []), [h])
  const later = useMemo(() => mergeDeadlineQuotes(h?.later ?? []), [h])
  const done = useMemo(() => mergeDeadlineQuotes(h?.done ?? []), [h])

  // 알림의 '지금 확인'으로 왔으면 그 카드가 보이게 (접힌 쪽에 있으면 편다)
  useEffect(() => {
    if (focus == null || !h) return
    if (later.some((d) => d.id === focus)) setMore(true)
    if (done.some((d) => d.id === focus)) setDoneOpen(true)
    const t = setTimeout(() => useStore.setState({ focusDeadline: null }), 2500)
    return () => clearTimeout(t)
  }, [focus, h, later, done])

  if (q.isLoading) return <LoadingDots label="기한 불러오는 중" />
  if (q.isError || !h) return <ErrorBox message={errMessage(q.error)} onRetry={() => void q.refetch()} />
  const alert = { on: h.alerts_on, time: h.alert_time }
  const reload = () => {
    useStore.setState({ focusDeadline: null }) // 카드를 건드렸으면 '지금 확인' 강조는 끝
    void qc.invalidateQueries({ queryKey: qk.deadlines })
  }
  const pickSegment = (seg: Exclude<Segment, ''>) => {
    if (seg === h.segment) return
    s.setSegment(seg)
    void s.syncDocSettings()
  }
  const card = (d: DeadlineOut) => <DeadlineCard key={d.id ?? d.code} d={d} alert={alert} focus={focus != null && d.id === focus} onChanged={reload} />
  const empty = !next.length && !done.length
  const osOn = !!me?.notify?.os && osPermission() === 'granted'
  return (
    <>
      <div className="appbar">
        <div>
          <h2>{h.title}</h2>
          {!empty && <div className="sub">{h.subtitle}</div>}
        </div>
        {/* 기한이 하나도 없으면 아래 카드에 '서류 넣기'가 있다 — 같은 버튼을 두 번 보여 주지 않는다 */}
        <AppbarActions add={!empty} />
      </div>
      <div className="chips" role="radiogroup" aria-label="읽는 서류">
        {SEGMENTS.map((g) => (
          <button key={g.code} type="button" role="radio" aria-checked={h.segment === g.code} className={'chip' + (h.segment === g.code ? ' on' : '')} onClick={() => pickSegment(g.code)}>
            {g.label}
          </button>
        ))}
      </div>
      {!empty && (
        <div className="band" id="deadlineBand" data-count={h.count}>
          <div className="n">{h.band.n}</div>
          <div>
            <div className="t">{h.band.title}</div>
            <div className="s">{h.band.sub}</div>
          </div>
        </div>
      )}
      {h.season_tip && <p className="notice">{h.season_tip}</p>}

      {empty ? (
        <div className="card" id="deadlinesEmpty" style={{ marginTop: 12 }}>
          <p className="ink mascot-row" style={{ fontWeight: 700 }}>
            <span>아직 기한이 없어요</span>
            <Mascot size={32} />
          </p>
          <p className="small" style={{ marginTop: 4 }}>
            서류를 넣으면 날짜를 찾아 기한 카드로 만들어요.
          </p>
          <div style={{ marginTop: 12 }}>
            <AddDocButton from="deadline" full />
          </div>
        </div>
      ) : (
        <div className="stack" id="deadlineNext" style={{ marginTop: 12 }}>
          {next.length === 0 && <p className="small muted">남은 기한이 없어요. 모두 처리했어요 🎉</p>}
          {next.map(card)}
        </div>
      )}
      {later.length > 0 && (
        <>
          <button className="acc foldbtn" type="button" aria-expanded={more} id="btnMoreDeadlines" onClick={() => setMore(!more)}>
            <span>{`기한 더 보기 ${later.length}건`}</span>
            <span className="chev" aria-hidden="true">
              ▾
            </span>
          </button>
          {more && <div className="stack">{later.map(card)}</div>}
        </>
      )}
      {done.length > 0 && (
        <>
          <button className="acc foldbtn" type="button" aria-expanded={doneOpen} id="btnDoneDeadlines" onClick={() => setDoneOpen(!doneOpen)}>
            <span>{`완료 ${done.length}건`}</span>
            <span className="chev" aria-hidden="true">
              ▾
            </span>
          </button>
          {doneOpen && <div className="stack">{done.map(card)}</div>}
        </>
      )}

      {h.segment === 'B' && h.season.length > 0 && (
        <>
          <h3 className="sec">
            시즌 일정 {h.season_label && <span className="tag yellow">{h.season_label}</span>}
          </h3>
          <p className="small muted">일반 일정이에요 — 내 사업에 해당하는지 확인하세요.</p>
          <div className="stack" id="seasonList" style={{ marginTop: 8 }}>
            {h.season.map((it) => (
              <div key={it.code} className="term season" data-season={it.code}>
                <div className="body">
                  <div className="t">
                    {it.title} <span className="dday soon">{it.dlabel}</span>
                  </div>
                  <div className="m">{[dueText({ due_date: it.due_date, dday: it.dday } as DeadlineOut), it.place, it.note].filter(Boolean).join(' · ')}</div>
                </div>
                <button
                  className="btn sm"
                  type="button"
                  disabled={it.added}
                  onClick={async () => {
                    try {
                      await api.addSeason(it.code)
                      track('season_add', { code: it.code.split('-')[0] })
                      reload()
                      s.showToast('내 기한에 넣었어요')
                    } catch (e) {
                      s.showToast(errMessage(e))
                    }
                  }}
                >
                  {it.added ? '넣음' : '내 기한에 추가'}
                </button>
              </div>
            ))}
          </div>
        </>
      )}

      {h.preview && (
        <>
          <h3 className="sec">알림은 이렇게 와요</h3>
          <NotificationPreview
            title={h.preview.title}
            body={h.preview.body}
            actions={deadlineActions(h.alert_time)}
            note={
              h.alerts_on
                ? `D-7 · D-3 · D-1 · 당일 ${h.alert_time}에 알려요. 버튼은 실제 알림처럼 동작해요.${osOn ? '' : ' 기기 알림은 설정 › 알림에서 켤 수 있어요.'}`
                : '기한 알림이 꺼져 있어요. 설정 › 알림에서 켤 수 있어요.'
            }
            onAction={(a) => {
              track('alert_preview', { action: a })
              void handleAlertAction(a, { kind: 'deadline', id: h.preview?.deadline_id ?? null }, 'preview').then(reload)
            }}
          />
          {osOn && (
            <button
              className="linkbtn"
              type="button"
              id="btnOsPreview"
              onClick={() => void showDeadlineNotification({ id: h.preview?.deadline_id ?? null, title: h.preview?.title ?? '', body: h.preview?.body ?? '', time: h.alert_time }, handleAlertAction)}
            >
              기기 알림으로도 보내 보기
            </button>
          )}
        </>
      )}
      {next.length + later.length > 0 && (
        <button
          className="rowlink"
          type="button"
          id="btnIcs"
          style={{ marginTop: 14 }}
          onClick={() => {
            const n = downloadIcs([...next, ...later])
            track('ics_export', { n: Math.max(0, n) })
            s.showToast(n > 0 ? `캘린더 파일을 내려받았어요 · ${n}건` : '이 브라우저에서는 파일로 내보내지 못해요')
          }}
        >
          <span>캘린더에 넣기</span>
          <span className="v">{`남은 기한 ${next.length + later.length}건 · .ics ›`}</span>
        </button>
      )}
      <p className="small muted" style={{ marginTop: 16 }}>
        계산한 날짜는 “확인 필요”, 확신이 낮으면 “전문가 확인 필요”로 표시해요. 공휴일은 반영하지 못하고, 규칙과 근거는 전문가 검수 전이에요.
      </p>
    </>
  )
}
