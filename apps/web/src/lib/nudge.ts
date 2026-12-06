/**
 * 빠진 곳을 짚어 준다 — 살짝 흔들고 화면 안으로 데려온다.
 * 아직 누를 수 없는 버튼을 흐리게 죽여 두지 않고, 누르면 무엇이 빠졌는지 알려 줄 때 함께 쓴다 (리뷰 반영 2026-11-26).
 * 움직임을 줄인 환경(prefers-reduced-motion)에서는 CSS 가 흔들림을 멈춘다.
 */
export function nudge(el: HTMLElement | null | undefined) {
  if (!el) return
  el.classList.remove('nudge')
  void el.offsetWidth // 같은 애니메이션을 다시 돌리려면 한 번 읽어야 한다
  el.classList.add('nudge')
  el.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
}
