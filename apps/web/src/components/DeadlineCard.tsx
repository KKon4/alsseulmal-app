import { useEffect, useRef, useState } from 'react'
import { api, errMessage, type DeadlineOut, type DeadlinePatch } from '../api/client'
import { ddayClass, deadlineTags, dueText, track } from '../lib/docs'
import { downloadIcs } from '../lib/ics'
import { snoozeUntil } from '../lib/osNotify'
import { useStore } from '../store'
import { Excerpt } from './Excerpt'
import { ExpertSheet } from './Sheets'

/**
 * 기한 카드 (R3, 보고서 그림 6): 체크 + 할 일 + D-day + 기한일·처리 장소 + 원문 발췌(날짜 강조) + 출처 태그.
 * 핵심은 '이 날짜가 어디서 왔는지'다 — 원문에 적힌 날짜는 발췌와 근거를, 원문에 없는 날짜는 "확인 필요"를,
 * 확신이 낮거나 대응이 전문 영역이면 "전문가 확인 필요"를 붙인다. 알리되 단정하지 않는다.
 * 카드를 누르면 펼쳐진다: 설명 · 근거 · 원문과 대조했어요 · 기준일/날짜 고치기 · 스누즈 · 전문가에게 확인하기.
 */
export function DeadlineCard({
  d,
  alert,
  focus,
  onChanged,
}: {
  d: DeadlineOut
  alert: { on: boolean; time: string } | null
  focus?: boolean
  /** 서버에 반영된 뒤 (목록을 다시 읽게) */
  onChanged?: (next: DeadlineOut, kind: 'done' | 'snooze' | 'verify' | 'edit' | 'anchor') => void
}) {
  const s = useStore()
  const [open, setOpen] = useState(!!focus)
  const [busy, setBusy] = useState(false)
  const [expert, setExpert] = useState(false)
  const [dateDraft, setDateDraft] = useState('')
  const [anchorDraft, setAnchorDraft] = useState('')
  const ref = useRef<HTMLDivElement | null>(null)
  const saved = d.id != null // 비회원 체험의 기한은 저장되지 않는다 → 보기만
  const time = alert?.time ?? '09:00'

  useEffect(() => {
    if (!focus) return
    setOpen(true)
    ref.current?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  }, [focus])

  const patch = async (body: DeadlinePatch, kind: 'done' | 'snooze' | 'verify' | 'edit' | 'anchor', toast?: string) => {
    if (d.id == null || busy) return
    setBusy(true)
    try {
      const next = await api.patchDeadline(d.id, body)
      onChanged?.(next, kind)
      if (toast) s.showToast(toast)
    } catch (e) {
      s.showToast(errMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const toggleOpen = () => {
    if (!open) track('deadline_view', { code: d.code, provenance: d.provenance })
    setOpen(!open)
  }
  const tags = deadlineTags(d, saved ? alert : null)
  const sourced = d.provenance === 'sourced' || d.provenance === 'computed'
  return (
    <div className={'dl-card' + (d.done ? ' done' : '') + (focus ? ' focus' : '')} ref={ref} data-deadline={d.id ?? d.code} data-provenance={d.provenance}>
      <button
        className={'cb' + (d.done ? ' done' : '')}
        type="button"
        role="checkbox"
        aria-checked={d.done}
        aria-label={`${d.title} 완료`}
        disabled={!saved || busy}
        onClick={() => {
          if (!d.done) track('deadline_done', { code: d.code })
          void patch({ done: !d.done }, 'done', d.done ? undefined : '완료했어요 · 잘하셨어요')
        }}
      >
        {d.done ? '✓' : ''}
      </button>
      <div className="dl-body">
        <button className="dl-head" type="button" aria-expanded={open} onClick={toggleOpen}>
          <span className={'dl-title' + (d.done ? ' done' : '')}>{d.title}</span>
          <span className={'dday ' + ddayClass(d)}>{d.done ? '완료' : d.dlabel}</span>
        </button>
        <div className="dl-meta">
          <b>{dueText(d)}</b>
          {d.place ? ` · ${d.place}` : ''}
        </div>
        {d.quote ? (
          <Excerpt quote={d.quote} hl={d.hl} sample={d.sample} tr={{ docId: d.document_id ?? null }} />
        ) : sourced ? (
          <div className="quote-box missing">원문 발췌는 서류를 넣은 기기에만 있어요. 설정에서 ‘원문 저장’을 켜면 어디서든 보여요.</div>
        ) : null}
        <div className="dl-tags">
          {tags.map((t) => (
            <span key={t.label} className={'dtag ' + t.cls}>
              {t.label}
            </span>
          ))}
        </div>
        {open && (
          <div className="dl-more">
            {d.note && <p>{d.note}</p>}
            <p className="small">
              <b>근거</b> <span>{d.basis || '원문'}</span>
            </p>
            {!sourced && d.provenance !== 'user' && <p className="small muted">원문에 적힌 날짜가 아니에요. 원문·기관에서 꼭 확인하세요.</p>}
            {d.doc_title && <p className="small muted">{`서류: ${d.doc_title}`}</p>}
            {saved && !d.done && (
              <div className="dl-actions">
                {!d.verified && d.provenance !== 'user' && (
                  <button
                    className="btn sm"
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      track('deadline_verify', { code: d.code, provenance: d.provenance })
                      void patch({ verified: true }, 'verify', '확인했다고 표시했어요')
                    }}
                  >
                    {sourced ? '원문과 대조했어요' : '날짜를 확인했어요'}
                  </button>
                )}
                <button
                  className="btn sm"
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    track('deadline_snooze', { action: 'snooze30' })
                    void patch({ snooze_until: snoozeUntil('snooze30', time) }, 'snooze', '30분 뒤에 다시 알릴게요')
                  }}
                >
                  30분 뒤 알림
                </button>
                <button
                  className="btn sm"
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    track('deadline_snooze', { action: 'tomorrow' })
                    void patch({ snooze_until: snoozeUntil('tomorrow', time) }, 'snooze', `내일 ${time}에 다시 알릴게요`)
                  }}
                >
                  {`내일 ${time}`}
                </button>
                <button
                  className="btn sm"
                  type="button"
                  onClick={() => {
                    const n = downloadIcs([d])
                    track('ics_export', { n: Math.max(0, n) })
                    s.showToast(n > 0 ? `캘린더 파일을 내려받았어요 · ${n}건` : '이 브라우저에서는 파일로 내보내지 못해요')
                  }}
                >
                  캘린더에 넣기
                </button>
                {d.snooze_until && (
                  <button className="linkbtn" type="button" disabled={busy} onClick={() => void patch({ snooze_until: '' }, 'snooze', '스누즈를 풀었어요')}>
                    스누즈 해제
                  </button>
                )}
              </div>
            )}
            {saved && !d.done && d.anchor && (
              <div className="dl-edit">
                <label>
                  <span className="small">{`기준일 (${d.anchor.label} ${d.anchor.date.slice(5).replace('-', '/')})이 바뀌었나요? 다시 계산해요`}</span>
                  <input type="date" aria-label={`${d.title} 기준일`} value={anchorDraft} onChange={(e) => setAnchorDraft(e.target.value)} />
                </label>
                <button
                  className="btn sm"
                  type="button"
                  disabled={busy || !anchorDraft}
                  onClick={() => {
                    track('deadline_edit', { kind: 'anchor', code: d.code })
                    void patch({ anchor_date: anchorDraft }, 'anchor', '기준일에 맞춰 다시 계산했어요').then(() => setAnchorDraft(''))
                  }}
                >
                  다시 계산
                </button>
              </div>
            )}
            {saved && !d.done && (
              <div className="dl-edit">
                <label>
                  <span className="small">날짜가 다른가요? 직접 고칠 수 있어요</span>
                  <input type="date" aria-label={`${d.title} 날짜`} value={dateDraft} onChange={(e) => setDateDraft(e.target.value)} />
                </label>
                <button
                  className="btn sm"
                  type="button"
                  disabled={busy || !dateDraft}
                  onClick={() => {
                    track('deadline_edit', { kind: 'date', code: d.code })
                    void patch({ due_date: dateDraft }, 'edit', '날짜를 고쳤어요').then(() => setDateDraft(''))
                  }}
                >
                  날짜 고치기
                </button>
              </div>
            )}
            {d.expert && (
              <button className="btn soft sm" type="button" style={{ marginTop: 8 }} onClick={() => setExpert(true)}>
                전문가에게 확인하기
              </button>
            )}
          </div>
        )}
      </div>
      {expert && <ExpertSheet title={d.title} onClose={() => setExpert(false)} />}
    </div>
  )
}
