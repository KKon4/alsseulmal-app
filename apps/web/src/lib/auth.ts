// 로그인 토큰 보관: 자동 로그인 켜짐 → localStorage, 꺼짐 → sessionStorage
import { load, remove, save, sload, sremove, ssave } from './storage'

const KEY = 'alss-auth'
export type StoredTokens = { access: string; refresh: string }

export function loadTokens(): { tokens: StoredTokens | null; remember: boolean } {
  const l = load<StoredTokens | null>(KEY, null)
  if (l?.access) return { tokens: l, remember: true }
  const s = sload<StoredTokens | null>(KEY, null)
  if (s?.access) return { tokens: s, remember: false }
  return { tokens: null, remember: true }
}

export function saveTokens(tokens: StoredTokens | null, remember: boolean) {
  remove(KEY)
  sremove(KEY)
  if (!tokens) return
  if (remember) save(KEY, tokens)
  else ssave(KEY, tokens)
}
