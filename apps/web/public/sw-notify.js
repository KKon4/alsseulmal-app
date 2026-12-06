// 알쓸말 알림 워커 — 기기 알림의 액션 버튼(지금 확인·지금 풀기·30분 뒤·내일 09:00)을 앱으로 되돌린다.
// (역공학 과제: Todoist 가 토스트 액션을 com.todoist:// 딥링크로 되돌리는 구조, benchmark/todoist 8.5절)
// 운영 빌드에서는 PWA 워커(vite-plugin-pwa 의 /sw.js)가 importScripts 로 이 파일을 불러오고,
// 개발 서버에서는 이 파일이 서비스 워커로 직접 등록된다 (lib/osNotify.ts registerSw).
// 상태는 여기에 두지 않는다 — 스누즈 시각은 앱이 서버에 저장한다(상태의 주인은 서버).
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))
self.addEventListener('notificationclick', (e) => {
  const data = e.notification.data || {}
  const action = e.action || (data.kind === 'learn' ? 'start' : 'open')
  e.notification.close()
  e.waitUntil(
    (async () => {
      const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      const c = wins.find((w) => 'focus' in w)
      if (c) {
        try {
          await c.focus()
        } catch {
          /* 포커스를 못 줘도 메시지는 보낸다 */
        }
        c.postMessage({ type: 'alss-action', action, data })
        return
      }
      const q = new URLSearchParams({ action, kind: String(data.kind || 'deadline') })
      if (data.id != null) q.set('id', String(data.id))
      await self.clients.openWindow('/?' + q.toString())
    })(),
  )
})
