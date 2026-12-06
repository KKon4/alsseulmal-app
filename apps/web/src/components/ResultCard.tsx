import { useRef } from 'react'
import type { ApiError } from '../api/client'
import { confidenceText, LOW } from '../lib/confidence'
import { copyText } from '../lib/copy'
import { FOREIGN_LABEL } from '../lib/labels'
import { useStore, type TrView } from '../store'

/** 번역 결과 카드 — SSE 토큰이 오는 대로 그리고(캐럿), done 이벤트에서 확신도·배지를 붙인다 */
export function ResultCard({
  result,
  notice,
  targetLabel,
  onContext,
  onSave,
  onAsk,
  saving,
}: {
  result: TrView
  notice: ApiError | null
  targetLabel: string
  onContext: () => void
  onSave: () => void
  onAsk?: () => void
  saving: boolean
}) {
  const showToast = useStore((s) => s.showToast)
  const outRef = useRef<HTMLDivElement | null>(null)
  const { done, phrase } = result
  const empty = done && !phrase
  const foreign = Object.entries(result.foreign ?? {})
  const conf = typeof result.confidence === 'number' ? result.confidence : null

  return (
    <div className="card result pop" id="result" data-done={done ? 'true' : 'false'} aria-busy={!done}>
      {done && !empty && (
        <button className="copy" type="button" id="btnCopy" onClick={() => copyText(phrase, outRef.current, showToast)}>
          복사
        </button>
      )}
      <span className="label ko">{targetLabel} 말로</span>
      {empty ? (
        <>
          <div className="out" id="outText" style={{ fontSize: 17 }} role="alert">
            {notice?.message ?? '결과가 없어요'}
          </div>
          {notice?.hint && <p className="small muted" style={{ marginTop: 6 }}>{notice.hint}</p>}
        </>
      ) : (
        <div className={'out' + (done ? '' : ' caret')} id="outText" aria-live="polite" ref={outRef}>
          {phrase}
        </div>
      )}
      <div className="meta">
        {result.meaning && (
          <div id="metaMean">
            <b>뜻:</b> {result.meaning}
            {result.mood ? (
              <>
                {' '}
                · <b>분위기:</b> {result.mood}
              </>
            ) : null}
          </div>
        )}
        {foreign.map(([code, v]) => (
          <div key={code} className="metaEn">
            <b>{FOREIGN_LABEL[code] ?? code}:</b> {v}
          </div>
        ))}
        {done && !empty && (
          <div className="row" style={{ gap: 6 }}>
            {conf !== null && <span className={'tag ' + (conf >= LOW ? 'teal' : 'danger')}>{confidenceText(conf)}</span>}
            {result.answered_by === 'dict' && <span className="tag yellow">사전 응답</span>}
            {result.gloss_regenerated && <span className="tag">다시 생성함</span>}
          </div>
        )}
        {result.context_hint && <div className="muted">{result.context_hint}</div>}
        {notice && !empty && (
          <div className="small" role="note" style={{ color: 'var(--danger)', fontWeight: 700 }}>
            {notice.message}
          </div>
        )}
      </div>
      {done && !empty && conf !== null && conf < LOW && onAsk && (
        <button className="btn ghost full" type="button" id="btnAskCommunity" style={{ marginTop: 10 }} onClick={onAsk}>
          확신도가 낮아요 · 커뮤니티에 묻기
        </button>
      )}
      {done && !empty && (
        <div className="actions">
          <button className="btn soft" type="button" data-go="context" onClick={onContext}>
            맥락 더 보기
          </button>
          <button className="btn" type="button" id="btnSave" onClick={onSave} disabled={saving}>
            {saving ? '저장 중…' : '학습 카드에 저장'}
          </button>
        </div>
      )}
    </div>
  )
}
