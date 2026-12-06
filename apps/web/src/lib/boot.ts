import { screenFromLocation, useStore } from '../store'

/** 첫 로드: 집단 목록, 딥 링크(/verify · /reset · /admin/verify · /oauth/{p}), 저장된 로그인 세션 */
export function boot() {
  const s = useStore.getState()
  s.loadGroups()
  const deep = screenFromLocation()
  if (deep.screen) {
    useStore.setState({ deepToken: deep.token, deepOAuth: deep.oauth })
    s.go(deep.screen)
  }
  s.bootSession()
}
