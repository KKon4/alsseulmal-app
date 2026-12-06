import type { ReactNode } from 'react'
import { LOGIN_NOTICE, TERMS_NOTICE, TERMS_SCREENS, useStore, type Screen } from '../store'

/** 로그인이 필요한 화면을 비회원이 열었을 때 (탭·버튼은 먼저 로그인 화면으로 보내지만, 만료 등 대비) */
export function LoginGate({ screen, children }: { screen: Screen; children: ReactNode }) {
  const authed = useStore((s) => !!s.tokens)
  const requireLogin = useStore((s) => s.requireLogin)
  const go = useStore((s) => s.go)
  if (authed) return <>{children}</>
  return (
    <div className="card" style={{ marginTop: 12 }} role="note">
      <p className="ink" style={{ fontWeight: 700 }}>
        {TERMS_SCREENS.includes(screen) ? TERMS_NOTICE : LOGIN_NOTICE}
      </p>
      <div className="stack" style={{ marginTop: 12 }}>
        <button className="btn primary full" type="button" onClick={() => requireLogin(screen)}>
          로그인
        </button>
        <button className="btn full" type="button" onClick={() => go('signup')}>
          회원가입
        </button>
      </div>
    </div>
  )
}
