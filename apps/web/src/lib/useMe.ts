import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { qk } from '../queryClient'
import { useStore } from '../store'

/** 내 정보 (GET /api/me) — 로그인했을 때만 */
export function useMe() {
  const authed = useStore((s) => !!s.tokens)
  return useQuery({ queryKey: qk.me, queryFn: api.me, enabled: authed })
}
