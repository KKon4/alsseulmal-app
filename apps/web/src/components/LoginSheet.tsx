import { useStore } from '../store'
import { Sheet } from './Sheet'

/** 비회원 체험 횟수를 다 쓰면 (TRIAL_EXHAUSTED) 뜨는 로그인 안내 — 서류 점검 체험 · 용어 찾기 */
export function LoginSheet() {
  const msg = useStore((s) => s.loginSheet)
  const close = useStore((s) => s.closeLoginSheet)
  const requireLogin = useStore((s) => s.requireLogin)
  const go = useStore((s) => s.go)
  if (!msg) return null
  return (
    <Sheet title="로그인이 필요해요" onClose={close} id="loginSheet">
      <p className="ink" style={{ fontWeight: 700 }}>
        {msg}
      </p>
      <p className="small muted" style={{ marginTop: 6 }}>
        로그인하면 계속 쓸 수 있고, 점검한 서류와 기한 카드가 저장돼 알림을 받아요.
      </p>
      <div className="stack" style={{ marginTop: 14 }}>
        <button className="btn primary full" type="button" onClick={() => requireLogin(useStore.getState().screen, '로그인하면 계속 쓸 수 있어요')}>
          로그인
        </button>
        <button
          className="btn full"
          type="button"
          onClick={() => {
            close()
            go('signup')
          }}
        >
          회원가입
        </button>
      </div>
    </Sheet>
  )
}
