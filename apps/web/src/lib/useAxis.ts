import { useStore } from '../store'

/** 축(세대·조직·국가)별 집단 칩 옵션 */
export function useAxis(axis: 'gen' | 'org' | 'lang') {
  const groups = useStore((s) => s.groups)
  return groups.filter((g) => g.axis === axis).map((g) => ({ code: g.code, label: g.label }))
}
