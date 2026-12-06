import { screenFromLocation, useStore } from '../store'

/** (개발용) 인증·재설정 링크: 같은 출처면 새로고침 없이 앱 안에서 연다 */
export function openDevLink(link: string, e?: { preventDefault: () => void }) {
  try {
    const u = new URL(link, window.location.href)
    const { screen, token } = screenFromLocation(u)
    if (screen) {
      e?.preventDefault()
      useStore.setState({ deepToken: token })
      useStore.getState().go(screen)
    }
  } catch {
    /* 잘못된 링크면 브라우저 기본 동작 */
  }
}
