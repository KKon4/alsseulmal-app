import type { ReactNode } from 'react'
import { useStore } from '../store'
import { ErrorBox, LoadingDots } from './Card'

/** 집단 목록(GET /api/groups)이 올 때까지 로딩·에러 */
export function GroupsGate({ children }: { children: ReactNode }) {
  const groups = useStore((s) => s.groups)
  const err = useStore((s) => s.groupsError)
  const reload = useStore((s) => s.loadGroups)
  if (err && !groups.length) return <ErrorBox message={err} onRetry={reload} />
  if (!groups.length) return <LoadingDots label="집단 불러오는 중" />
  return <>{children}</>
}
