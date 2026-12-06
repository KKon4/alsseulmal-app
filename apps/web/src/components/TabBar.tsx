import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { mainTabs, type MainTab } from '../lib/tabs'
import { qk } from '../queryClient'
import { useStore } from '../store'
import { MainIcons } from './Icons'

/** 하단 탭: 문서 · 기한 · 용어 · 설정 — 보고서 그림 6. '기한' 탭의 숫자 = 처리할 기한 수(배지와 같은 값). 용어 = 서류 용어(ADR-016) */
export function TabBar({ active }: { active: string }) {
  const s = useStore()
  const authed = !!s.tokens
  const items = mainTabs()
  // lib/desktop.ts 와 같은 쿼리를 공유한다 (요청은 한 번)
  const count = useQuery({ queryKey: qk.deadlines, queryFn: api.deadlines, enabled: authed }).data?.count ?? 0
  const open = (tab: MainTab) => {
    if (tab === 'docs') s.go('docs')
    else if (tab === 'deadlines') s.openDeadline(null) // 비회원이면 로그인 안내로
    else if (tab === 'terms') s.go('terms')
    else s.go('settings')
  }
  return (
    <nav className="tabbar" id="tabbar" aria-label="주요 탭" style={{ gridTemplateColumns: `repeat(${items.length},1fr)` }}>
      {items.map((t) => (
        <button
          key={t.tab}
          className={'tab' + (active === t.tab ? ' on' : '')}
          type="button"
          data-tab={t.tab}
          aria-current={active === t.tab ? 'page' : undefined}
          onClick={() => open(t.tab)}
        >
          {MainIcons[t.tab]}
          <span>{t.label}</span>
          {t.tab === 'deadlines' && count > 0 && (
            <span className="tabcount" aria-label={`처리할 기한 ${count}건`}>
              {count > 99 ? '99+' : count}
            </span>
          )}
        </button>
      ))}
    </nav>
  )
}
