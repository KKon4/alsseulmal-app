import { useSyncExternalStore } from 'react'

/**
 * 데모 무대(폰 프레임·자동 재생)는 `?demo=1`로 열 때만. 기본 화면은 제품 레이아웃이다.
 * 자동 재생은 일회 계정을 만들므로 운영 빌드에서는 VITE_ENABLE_DEMO=true로 빌드했을 때만 켠다.
 * go()가 주소의 쿼리를 지우므로(cleanUrl) 모듈을 불러올 때 한 번만 읽는다.
 */
export const DEMO_ENABLED = import.meta.env.DEV || import.meta.env.VITE_ENABLE_DEMO === 'true'
export const DEMO_MODE = DEMO_ENABLED && typeof window !== 'undefined' && new URLSearchParams(window.location.search).has('demo')

/** 넓은 화면(PC·태블릿 가로): 왼쪽 사이드 내비게이션, 좁으면 하단 탭 */
export const WIDE_QUERY = '(min-width: 900px)'

function subscribe(cb: () => void) {
  const m = window.matchMedia?.(WIDE_QUERY)
  m?.addEventListener?.('change', cb)
  return () => m?.removeEventListener?.('change', cb)
}
const snapshot = () => !DEMO_MODE && !!window.matchMedia?.(WIDE_QUERY).matches

/** CSS로 숨기지 않고 하나만 렌더링한다 (탭이 두 벌 생기지 않게) */
export function useWide() {
  return useSyncExternalStore(subscribe, snapshot, () => false)
}
