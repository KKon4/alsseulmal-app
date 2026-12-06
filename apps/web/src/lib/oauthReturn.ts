// 소셜 로그인은 페이지를 떠났다 돌아온다 → 돌아갈 화면·자동 로그인·대기 중 저장을 sessionStorage에 잠깐 보관
import type { Screen } from '../store'
import { sload, sremove, ssave } from './storage'

const KEY = 'alss-oauth-return'
export type OAuthReturn = { afterLogin: Screen | null; pendingSave: string | null; remember: boolean }

export function saveOAuthReturn(v: OAuthReturn) {
  ssave(KEY, v)
}
export function takeOAuthReturn(): OAuthReturn | null {
  const v = sload<OAuthReturn | null>(KEY, null)
  sremove(KEY)
  return v
}

// 로그인 CSRF 방지: 인가 URL의 state를 보관했다가 콜백의 state와 맞춰 본다 (한 번 쓰면 지움)
const stateKey = (provider: string) => `alss-oauth-state:${provider}`
export function saveOAuthState(provider: string, state: string) {
  ssave(stateKey(provider), state)
}
export function takeOAuthState(provider: string): string | null {
  const v = sload<string | null>(stateKey(provider), null)
  sremove(stateKey(provider))
  return v
}
