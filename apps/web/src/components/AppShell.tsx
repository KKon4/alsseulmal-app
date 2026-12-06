import type { ReactNode } from 'react'
import { useWide } from '../lib/layout'
import type { Screen } from '../store'
import { useDesktopIntegration } from '../lib/desktop'
import { QuickEntry } from './QuickEntry'
import { SideNav } from './SideNav'
import { TabBar } from './TabBar'
import { Toast } from './Toast'

/** 배지(처리할 기한 수)·기기 알림·재동기화·딥링크 (lib/desktop.ts) — 훅만 돌리고 그리지 않는다 */
function DesktopIntegration() {
  useDesktopIntegration()
  return null
}

/**
 * 제품 레이아웃: 좁은 화면은 전체 화면 + 하단 탭, 넓은 화면은 왼쪽 사이드 내비게이션 + 가운데 본문.
 * nav=false 화면(스플래시·온보딩·로그인 등)은 내비게이션 없이 가운데 좁은 칼럼 (넓은 화면에선 위에 브랜드 바).
 */
export function AppShell({ screen, tab, nav, children }: { screen: Screen; tab: string; nav: boolean; children: ReactNode }) {
  const wide = useWide()
  return (
    <div className={'app' + (wide ? ' wide' : '')} data-layout={nav ? 'main' : 'focus'}>
      <DesktopIntegration />
      {nav && <QuickEntry />}
      {nav && wide && <SideNav screen={screen} tab={tab} />}
      <main className="app-main">
        {!nav && wide && screen !== 'splash' && (
          <header className="topbar">
            <span className="ring" aria-hidden="true" data-nt="">
              말
            </span>
            <span data-nt="">
              알쓸<b>말</b>
            </span>
          </header>
        )}
        <div className="screens" id="screens">
          {children}
          <Toast />
        </div>
        {nav && !wide && <TabBar active={tab} />}
      </main>
    </div>
  )
}
