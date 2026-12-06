import { useWide } from '../lib/layout'
import { useStore } from '../store'
import { AddDocButton } from './AddDocButton'
import { PersonIcon } from './Icons'

/**
 * 앱바 오른쪽: "서류 넣기" 전역 버튼 · 마이페이지(비회원이면 로그인).
 * 설정은 하단 탭으로 옮겼다(ADR-015). 넓은 화면에선 사이드 내비게이션에 있으므로 숨김
 */
export function AppbarActions({ add = true }: { add?: boolean }) {
  const authed = useStore((s) => !!s.tokens)
  const go = useStore((s) => s.go)
  const requireLogin = useStore((s) => s.requireLogin)
  const wide = useWide()
  if (wide) return null
  return (
    <div className="row" style={{ gap: 4, flexWrap: 'nowrap' }}>
      {add && <AddDocButton from="button" />}
      <button
        className="iconbtn"
        type="button"
        aria-label={authed ? '마이페이지' : '로그인'}
        data-go="mypage"
        onClick={() => (authed ? go('mypage') : requireLogin('mypage'))}
      >
        <PersonIcon />
      </button>
    </div>
  )
}
