// 앱 배지 = 처리할 기한 수 (임차인: 이번 주 / 사업주: 이번 달) — 11주차 피벗(ADR-015)에서 의미를 바꿨다.
// 역공학 과제(Todoist 의 '오늘 마감 수' 배지, benchmark/todoist 6절)에서 만든 것: 숫자 하나의 의미 · 999+ 상한 · 0이면 숨김
// 탭 제목 "(n) 알쓸말" + 설치형(PWA) 앱 아이콘 배지(setAppBadge) + 마지막 값을 기기에 남겨 로드 전에도 맞는다
import { load, save } from './storage'

const KEY = 'alss-badge'
type BadgeNav = Navigator & { setAppBadge?: (n: number) => Promise<void>; clearAppBadge?: () => Promise<void> }

export function applyBadge(n: number) {
  const v = Math.max(0, Math.floor(Number.isFinite(n) ? n : 0))
  try {
    document.title = v > 0 ? `(${v > 999 ? '999+' : v}) 알쓸말` : '알쓸말'
  } catch {
    /* 비브라우저 */
  }
  const nav = navigator as BadgeNav
  try {
    if (v > 0) void nav.setAppBadge?.(v)?.catch(() => undefined)
    else void nav.clearAppBadge?.()?.catch(() => undefined)
  } catch {
    /* 미지원 */
  }
  save(KEY, v)
}

export const loadBadge = () => load<number>(KEY, 0)
