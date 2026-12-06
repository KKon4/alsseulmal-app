import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { AppbarActions } from '../components/AppbarActions'
import { ErrorBox, LoadingDots } from '../components/Card'
import { ChevIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { copyText } from '../lib/copy'
import { labelOf } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore, type ChipKind } from '../store'

const ROLE: Record<string, string> = { now: '지금 조직', prev: '이전 직장', gen: '세대' }
const CHIP_LABEL: Record<ChipKind, string> = { relation: '관계', situation: '상황', mood: '분위기' }

function polarityTag(p: number): { cls: string; text: string } {
  if (p < 0) return { cls: 'danger', text: '부정 · 거절 쪽' }
  if (p > 0) return { cls: 'teal', text: '긍정' }
  return { cls: '', text: '중립' }
}

export function Context() {
  return (
    <section className="screen active" id="context">
      <div className="appbar">
        <div>
          <h2>맥락 해설</h2>
          <div className="sub">같은 말, 다른 뜻</div>
        </div>
        <AppbarActions />
      </div>
      <LoginGate screen="context">
        <ContextBody />
      </LoginGate>
    </section>
  )
}

function ContextBody() {
  const s = useStore()
  const { groups, contextText, contextFrom, contextTrId, context, contextNotice, contextLoading, contextError, loadContext, chips, recLoading, recError } = s
  const [accOpen, setAccOpen] = useState(false)
  const sayRef = useRef<HTMLDivElement | null>(null)
  const spike = useQuery({ queryKey: qk.dict('스파이크', ''), queryFn: () => api.dict('스파이크'), enabled: accOpen })

  useEffect(() => {
    loadContext()
  }, [loadContext, contextText])

  const chipValue = (k: ChipKind) => {
    const v = chips[k] ?? context?.chips[k]
    return v && v !== '미지정' ? v : '미지정'
  }

  return (
    <div className="stack">
      <div className="card">
        <span className="label ko">{contextFrom === 'sample' ? '팀장이 한 말' : '해설할 말'}</span>
        <div className="quote" style={{ marginTop: 8 }}>
          {contextText}
        </div>
        <p className="small muted" style={{ marginTop: 10 }}>
          이 말은 조직마다 다릅니다
        </p>
      </div>

      {contextLoading && <LoadingDots label="해설 불러오는 중" />}
      {contextError && <ErrorBox message={contextError} onRetry={loadContext} />}

      {context && (
        <>
          {context.comparisons.length > 0 ? (
            <div className="cmp">
              {context.comparisons.map((c) => {
                const tag = polarityTag(c.polarity)
                return (
                  <div className="card pop" key={c.group + c.role}>
                    <div className="who">
                      {ROLE[c.role] ?? c.role} ({labelOf(groups, c.group)})
                    </div>
                    <div className="val">{c.verdict}</div>
                    {c.detail && c.detail !== c.verdict && (
                      <p className="small muted" style={{ marginTop: 4 }}>
                        {c.detail}
                      </p>
                    )}
                    <div className="row" style={{ gap: 6, marginTop: 10 }}>
                      <span className={'tag ' + tag.cls} style={{ marginTop: 0 }}>
                        {tag.text}
                      </span>
                      <span className="tag" style={{ marginTop: 0 }}>
                        {c.basis}
                      </span>
                    </div>
                  </div>
                )
              })}
            </div>
          ) : (
            <div className="empty">비교할 집단 해설이 아직 없어요.</div>
          )}
          <div className="card dark pop" id="recCard">
            <span className="label ko">추천 대응</span>
            {/* 칩을 탭하면 다음 값으로 — 추천 문장만 다시 생성 (비교 카드는 그대로) */}
            <div className="row" style={{ marginTop: 10 }} role="group" aria-label="상황 칩">
              {(Object.keys(CHIP_LABEL) as ChipKind[]).map((k) => (
                <button
                  className="chip"
                  type="button"
                  key={k}
                  data-chip={k}
                  disabled={recLoading}
                  aria-label={`${CHIP_LABEL[k]}: ${chipValue(k)} (탭하면 바꿔요)`}
                  onClick={() => s.cycleChip(k)}
                >
                  {CHIP_LABEL[k]}: {chipValue(k)}
                </button>
              ))}
            </div>
            <p className="small" style={{ marginTop: 12, color: 'var(--inv-muted)' }}>
              이렇게 말해 보세요
            </p>
            {recLoading ? (
              <LoadingDots label="추천 문장 다시 만드는 중" style={{ justifyContent: 'flex-start' }} />
            ) : (
              <div className="big" id="recSay" ref={sayRef}>
                “{context.recommendation.say}”
              </div>
            )}
            {recError && (
              <p className="small" role="alert" style={{ marginTop: 6, color: 'var(--inv-accent)', fontWeight: 700 }}>
                {recError}
              </p>
            )}
            {context.recommendation.why && !recLoading && (
              <p className="small" style={{ marginTop: 8, color: 'var(--inv-muted)' }}>
                {context.recommendation.why}
              </p>
            )}
            <p className="small" style={{ marginTop: 6, color: 'var(--inv-muted)' }}>
              참고용 — 상황에 맞게 다듬어 쓰세요
            </p>
            <div className="ans-actions" style={{ marginTop: 12 }}>
              <button
                className="btn"
                type="button"
                id="btnCopyRec"
                disabled={recLoading}
                onClick={() => copyText(context.recommendation.say, sayRef.current, s.showToast)}
              >
                복사
              </button>
              <button
                className="btn primary"
                type="button"
                id="btnSaveRec"
                disabled={s.saving}
                onClick={() => {
                  // 저장 API는 번역 단위 (POST /translate/{id}/save) — 번역에서 온 해설만 저장할 수 있다
                  if (contextTrId) s.saveTranslation(contextTrId)
                  else s.showToast('번역 결과에서 ‘맥락 더 보기’로 들어오면 카드로 저장할 수 있어요')
                }}
              >
                {s.saving ? '저장 중…' : '카드 저장'}
              </button>
            </div>
          </div>
          {contextNotice && (
            <p className="small" role="note" style={{ color: 'var(--danger)', fontWeight: 700 }}>
              {contextNotice.message}
            </p>
          )}
        </>
      )}

      <div className="card">
        <button className="acc" type="button" id="accBtn" aria-expanded={accOpen} aria-controls="accBody" onClick={() => setAccOpen(!accOpen)}>
          <span>또 다른 예: “스파이크 쳤다”</span>
          <ChevIcon />
        </button>
        {accOpen && (
          <div className="accbody" id="accBody">
            {spike.isLoading && <LoadingDots label="불러오는 중" style={{ minHeight: 24 }} />}
            {spike.isError && <p className="small muted">예문을 불러오지 못했어요</p>}
            {spike.data?.length === 0 && <p className="small muted">사전에 아직 없어요</p>}
            {spike.data?.map((t) => (
              <div className="kv" key={t.term_id + t.group}>
                <b>{labelOf(groups, t.group)}</b>
                <span>{t.meaning}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
