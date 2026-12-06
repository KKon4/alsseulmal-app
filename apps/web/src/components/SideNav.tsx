import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { api } from '../api/client'
import { features, o1On } from '../lib/features'
import { tabs } from '../lib/tabs'
import { useMe } from '../lib/useMe'
import { qk } from '../queryClient'
import { useStore, type Screen } from '../store'
import { AddDocButton } from './AddDocButton'
import { GearIcon, InboxIcon, MainIcons, PersonIcon, TabIcons } from './Icons'

type Item = { key: string; label: string; icon: ReactNode; open: () => void; count?: number; sub?: number }

// 하단 탭에 없는 화면은 사이드에서 가까운 항목을 켠다
const ACTIVE: Partial<Record<Screen, string>> = {
  'doc-new': 'docs',
  doc: 'docs',
  inbox: 'inbox',
  'community-ask': 'dictionary',
  'community-answer': 'inbox',
  mypage: 'mypage',
  quiz: 'mypage',
  'admin-verify': 'mypage',
  settings: 'settings',
}

/**
 * 넓은 화면의 왼쪽 내비게이션 — 하단 탭(TabBar) 대신.
 * 위: "서류 넣기" · 문서 · 기한 · 용어(서류 용어) / 가운데: 옵션 모듈 O1(조직 말 찾기·학습·사전 — 기능 스위치가 켜진 빌드만) / 아래: 마이페이지·설정
 */
export function SideNav({ screen, tab }: { screen: Screen; tab: string }) {
  const s = useStore()
  const authed = !!s.tokens
  const count = useQuery({ queryKey: qk.deadlines, queryFn: api.deadlines, enabled: authed }).data?.count ?? 0
  const o1 = o1On(s.o1)
  const active = ACTIVE[screen] ?? (tab === 'terms' ? screen : tab)
  const main: Item[] = [
    { key: 'docs', label: '문서', icon: MainIcons.docs, open: () => s.go('docs') },
    { key: 'deadlines', label: '기한', icon: MainIcons.deadlines, open: () => s.openDeadline(null), count },
    { key: 'terms', label: '용어', icon: MainIcons.terms, open: () => s.go('terms') },
  ]
  // 용어(옵션 모듈)의 '학습' 옆 숫자 = 오늘 남은 카드 수 — 앱 배지와는 따로다
  const due = useQuery({ queryKey: qk.learnHome, queryFn: api.learnHome, enabled: authed && o1 && s.onboarded }).data?.due ?? 0
  const terms: Item[] = o1
    ? tabs().map((t) => ({ key: t.tab, label: t.label, icon: TabIcons[t.tab], open: () => s.openTerms(t.tab), sub: t.tab === 'learn' ? due : 0 }))
    : []
  const inbox: Item[] = o1 && features.community ? [{ key: 'inbox', label: '질문함', icon: <InboxIcon />, open: () => s.openTerms('inbox') }] : []
  const foot: Item[] = [
    ...(authed ? [{ key: 'mypage', label: '마이페이지', icon: <PersonIcon />, open: () => s.go('mypage') }] : []),
    { key: 'settings', label: '설정', icon: <GearIcon />, open: () => s.go('settings') },
  ]

  const link = (it: Item) => (
    <button
      key={it.key}
      className={'side-item' + (active === it.key ? ' on' : '')}
      type="button"
      data-tab={it.key}
      aria-current={active === it.key ? 'page' : undefined}
      onClick={it.open}
    >
      {it.icon}
      <span>{it.label}</span>
      {!!it.count && (
        <span className="side-count" aria-label={`처리할 기한 ${it.count}건`}>
          {it.count > 99 ? '99+' : it.count}
        </span>
      )}
      {!!it.sub && (
        <span className="side-count sub" aria-label={`오늘 남은 카드 ${it.sub}장`}>
          {it.sub > 99 ? '99+' : it.sub}
        </span>
      )}
    </button>
  )

  return (
    <aside className="side" id="sidenav">
      <button className="side-brand" type="button" aria-label="알쓸말 홈" onClick={() => s.go('docs')}>
        <span className="ring" aria-hidden="true" data-nt="">
          말
        </span>
        <span data-nt="">
          알쓸<b>말</b>
        </span>
      </button>
      <AddDocButton from="button" full />
      <nav className="side-nav" aria-label="주요 메뉴" style={{ marginTop: 10 }}>
        {main.map(link)}
        {terms.length > 0 && (
          <>
            <div className="side-sep" role="separator"></div>
            <div className="side-label">용어 · 조직 말 학습 (옵션)</div>
            {terms.map(link)}
            {inbox.map(link)}
          </>
        )}
        <div className="side-sep" role="separator"></div>
        {foot.map(link)}
      </nav>
      <div className="side-foot">{authed ? <Account /> : <Guest />}</div>
    </aside>
  )
}

function Account() {
  const me = useMe()
  const u = me.data
  if (!u) return null
  return (
    <div className="side-user" id="sideUser">
      <div className="avatar" aria-hidden="true">
        {(u.nickname || '?').slice(0, 1)}
      </div>
      <div style={{ minWidth: 0 }}>
        <div className="nm">{u.nickname}</div>
        <div className="em">{u.email}</div>
      </div>
    </div>
  )
}

function Guest() {
  const go = useStore((s) => s.go)
  const requireLogin = useStore((s) => s.requireLogin)
  return (
    <>
      <p className="small muted" style={{ padding: '0 4px' }}>
        로그인 없이도 서류 점검을 체험할 수 있어요. 가입하면 기한 카드를 저장하고 알림을 받아요.
      </p>
      <button className="btn primary full" type="button" onClick={() => requireLogin()}>
        로그인
      </button>
      <button className="btn full" type="button" onClick={() => go('signup')}>
        회원가입
      </button>
    </>
  )
}
