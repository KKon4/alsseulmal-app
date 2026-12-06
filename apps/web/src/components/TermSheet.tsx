import { useQuery } from '@tanstack/react-query'
import { api, errMessage } from '../api/client'
import { labelOf, tagClass } from '../lib/labels'
import { qk } from '../queryClient'
import { useStore } from '../store'
import { ErrorBox, LoadingDots } from './Card'
import { Sheet } from './Sheet'

/** 사전 상세: GET /api/dict/{term_id} — 집단별 뜻·대응 표현·예문 */
export function TermSheet({ termId, title, onClose }: { termId: number; title: string; onClose: () => void }) {
  const groups = useStore((s) => s.groups)
  const safe = useStore((s) => s.hideExplicit)
  const q = useQuery({ queryKey: qk.term(termId, safe), queryFn: () => api.term(termId, safe) })
  const d = q.data
  return (
    <Sheet title={d?.term ?? title} onClose={onClose} id="termSheet">
      {q.isLoading && <LoadingDots label="뜻 불러오는 중" />}
      {q.isError && <ErrorBox message={errMessage(q.error)} onRetry={() => q.refetch()} />}
      {d && (
        <div className="stack">
          {d.variants.length > 0 && <p className="small muted">비슷한 표기: {d.variants.join(', ')}</p>}
          {d.status === 'ai_candidate' && (
            <p className="small muted">
              <span className="tag teal">내 저장</span> AI가 먼저 만든 뜻이에요. 사람이 검증하면 바뀔 수 있어요.
            </p>
          )}
          {d.senses.length === 0 && <div className="empty">아직 등록된 뜻이 없어요.</div>}
          {(d.hidden_examples ?? 0) > 0 && (
            <p className="small muted" role="note">
              수위 높은 예문 {d.hidden_examples}건을 가렸어요 · 설정에서 끌 수 있어요
            </p>
          )}
          {d.senses.map((s) => (
            <div className="card" key={s.id}>
              <div className="row" style={{ gap: 6 }}>
                <span className={'tag ' + tagClass(groups, s.group)}>{labelOf(groups, s.group)}</span>
                <span className={'tag' + (s.verified ? ' teal' : '')}>{s.verified ? '검증됨' : '검증 전'}</span>
                {s.register && <span className="tag">{s.register}</span>}
                <span className="tag">{s.polarity < 0 ? '부정' : s.polarity > 0 ? '긍정' : '중립'}</span>
              </div>
              <p className="ink" style={{ marginTop: 8, fontWeight: 700 }}>
                {s.meaning}
              </p>
              {s.equivalents.length > 0 && (
                <div className="accbody">
                  {s.equivalents.map((e, i) => (
                    <div className="kv" key={i}>
                      <b>{labelOf(groups, e.group)}</b>
                      <span>{e.phrase}</span>
                    </div>
                  ))}
                </div>
              )}
              {s.examples.map((ex, i) => (
                <p className="small muted" key={i} style={{ marginTop: 6 }}>
                  “{ex.text}”{ex.situation ? ` · ${ex.situation}` : ''}
                </p>
              ))}
            </div>
          ))}
        </div>
      )}
    </Sheet>
  )
}
