import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { tabs, type TabKey } from '../lib/tabs'
import { track } from '../lib/docs'
import { useWide } from '../lib/layout'
import { qk } from '../queryClient'
import { useStore } from '../store'

/**
 * 옵션 모듈 O1(조직 말 학습) 안의 하위 탭: 찾기 · 학습 · 사전 (예전 주요 탭).
 * 아래 띠는 핵심 제품으로 가는 길 — 클릭 수가 O1 → 문서 점검 전환 지표다 (BMC: 무료→유료 전환율 3%).
 * 넓은 화면에서는 사이드 내비게이션에 같은 항목이 있어 하위 탭은 그리지 않는다.
 * '학습' 옆 숫자 = 오늘 남은 카드 수 (ADR-014의 학습 탭 배지가 여기로 왔다 — 앱 배지·주요 탭의 숫자는 기한 수 하나뿐이다).
 */
export function TermsNav({ active }: { active: TabKey }) {
  const s = useStore()
  const wide = useWide()
  const due = useQuery({ queryKey: qk.learnHome, queryFn: api.learnHome, enabled: !!s.tokens && s.onboarded }).data?.due ?? 0
  return (
    <div className="termsnav">
      {!wide && (
        <div className="seg" role="tablist" aria-label="용어 메뉴">
          {tabs().map((t) => (
            <button key={t.tab} type="button" role="tab" aria-selected={active === t.tab} className={active === t.tab ? 'on' : ''} data-sub={t.tab} onClick={() => s.openTerms(t.tab)}>
              {t.label}
              {t.tab === 'learn' && due > 0 && (
                <span className="subcount" aria-label={`오늘 남은 카드 ${due}장`}>
                  {due > 99 ? '99+' : due}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
      <button
        className="o1-cta"
        type="button"
        id="o1Cta"
        onClick={() => {
          track('o1_cta', { from: active })
          s.openDocNew('o1')
        }}
      >
        <span>계약서·고지서·공문도 읽어 드려요 — 확인할 곳과 기한을 원문 근거와 함께</span>
        <b>서류 넣기 ›</b>
      </button>
    </div>
  )
}
