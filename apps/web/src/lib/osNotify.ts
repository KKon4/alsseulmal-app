// 기기(OS) 알림 — 역공학 과제(Todoist 리마인더 알림 + 완료/스누즈 액션, benchmark/todoist 5절)에서 만든 것을
// 11주차 피벗(ADR-015)에서 기한 알림으로 넓혔다: 같은 권한·서비스 워커·스누즈 규칙, 문구와 액션 이름만 다르다.
//  기한 알림(R3): 지금 확인 · 30분 뒤 · 내일 09:00   /   학습 알림(옵션 모듈 O1): 지금 풀기 · 30분 뒤 · 내일 09:00
// 알림은 서비스 워커(public/sw-notify.js)의 showNotification 으로 띄워 액션 버튼을 붙이고,
// 서비스 워커가 없으면 new Notification() 으로 클릭만 받는다. 권한이 없으면 조용히 앱 내 알림으로 남는다.

export type OsPermission = NotificationPermission | 'unsupported'
export type LearnAction = 'start' | 'snooze30' | 'tomorrow'
export type AlertAction = 'open' | 'snooze30' | 'tomorrow'
export type AlertKind = 'deadline' | 'season' | 'learn'
export type AlertData = { kind: AlertKind; id?: number | null }
export const LEARN_TAG = 'alss-learn'
export const LEARN_ACTIONS: { action: LearnAction; title: string }[] = [
  { action: 'start', title: '지금 풀기' },
  { action: 'snooze30', title: '30분 뒤' },
  { action: 'tomorrow', title: '내일 09:00' },
]
/** 기한 알림의 액션 (보고서 표 3·그림 6). '내일 hh:mm'은 사용자의 알림 시각을 따른다 */
export const deadlineActions = (time = '09:00'): { action: AlertAction; title: string }[] => [
  { action: 'open', title: '지금 확인' },
  { action: 'snooze30', title: '30분 뒤' },
  { action: 'tomorrow', title: `내일 ${time}` },
]
/** 같은 기한의 알림은 쌓지 않고 바꾼다 (Todoist: 같은 tag 는 교체) */
export const deadlineTag = (id: number | null | undefined) => `alss-deadline-${id ?? 'x'}`

export const osSupported = () => typeof window !== 'undefined' && 'Notification' in window
export const osPermission = (): OsPermission => (osSupported() ? Notification.permission : 'unsupported')

export async function requestOsPermission(): Promise<OsPermission> {
  if (!osSupported()) return 'unsupported'
  try {
    return await Notification.requestPermission()
  } catch {
    return Notification.permission
  }
}

/**
 * 알림 액션을 받아 줄 서비스 워커. 운영 빌드에서는 PWA 워커(/sw.js, vite-plugin-pwa)가 sw-notify.js 를 불러오고
 * 스스로 등록되므로 여기서는 기다리기만 한다. 개발 서버에는 PWA 워커가 없어 sw-notify.js 를 직접 등록한다.
 */
export async function registerSw(): Promise<ServiceWorkerRegistration | null> {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return null
  try {
    const cur = await navigator.serviceWorker.getRegistration()
    if (cur) return cur
    return await navigator.serviceWorker.register(import.meta.env.DEV ? '/sw-notify.js' : '/sw.js')
  } catch {
    return null
  }
}

export function learnNotificationText(p: { due: number; word?: string | null; meaning?: string | null }) {
  const title = p.due > 0 ? `오늘 복습할 카드 ${p.due}장` : '오늘의 말이 기다려요'
  const body = p.word ? `오늘의 말 “${p.word}”${p.meaning ? ` — ${p.meaning}` : ''}` : '학습 탭에서 오늘의 카드를 풀어 보세요'
  return { title, body }
}

/** '30분 뒤' / '내일 hh:mm'(알림 시각) → 스누즈 시각(ISO). 'start'·'open'은 null */
export function snoozeUntil(a: LearnAction | AlertAction, time = '09:00', now = new Date()): string | null {
  if (a === 'snooze30') return new Date(now.getTime() + 30 * 60_000).toISOString()
  if (a === 'tomorrow') {
    const [h, m] = time.split(':').map((x) => Number(x))
    const d = new Date(now)
    d.setDate(d.getDate() + 1)
    d.setHours(Number.isFinite(h) ? h : 9, Number.isFinite(m) ? m : 0, 0, 0)
    return d.toISOString()
  }
  return null
}

type LooseOptions = NotificationOptions & { actions?: { action: string; title: string }[]; renotify?: boolean }
export type AlertSpec = { title: string; body: string; tag: string; data: AlertData; actions: { action: string; title: string }[] }

/** 기기 알림 1건. 서비스 워커가 있으면 액션 버튼까지, 없으면 클릭 = 첫 번째 액션. 권한 없으면 false */
export async function showAlert(spec: AlertSpec, onAction?: (action: string, data: AlertData) => void): Promise<boolean> {
  if (osPermission() !== 'granted') return false
  const opts: LooseOptions = { body: spec.body, tag: spec.tag, icon: '/icon-192.png', badge: '/icon-192.png', data: spec.data, renotify: true }
  try {
    const reg = 'serviceWorker' in navigator ? await navigator.serviceWorker.getRegistration() : null
    if (reg) {
      await reg.showNotification(spec.title, { ...opts, actions: spec.actions } as NotificationOptions) // actions 는 lib.dom 타입에 없다
      return true
    }
  } catch {
    /* 서비스 워커 없음 → 아래 폴백 */
  }
  try {
    const n = new Notification(spec.title, opts)
    n.onclick = () => {
      try {
        window.focus()
      } catch {
        /* */
      }
      onAction?.(spec.actions[0]?.action ?? 'open', spec.data)
      n.close()
    }
    return true
  } catch {
    return false
  }
}

/** 학습 알림 (옵션 모듈 O1) */
export function showLearnNotification(
  p: { due: number; word?: string | null; meaning?: string | null },
  onAction?: (a: LearnAction) => void,
): Promise<boolean> {
  return showAlert({ ...learnNotificationText(p), tag: LEARN_TAG, data: { kind: 'learn' }, actions: LEARN_ACTIONS }, (a) => onAction?.(a as LearnAction))
}

/** 기한 알림 (R3): '전입신고 D-3 · 11/28까지' / '주민센터 또는 정부24 · 특약 ③ 기준' */
export function showDeadlineNotification(
  p: { id: number | null; title: string; body: string; time?: string; kind?: 'deadline' | 'season' },
  onAction?: (action: string, data: AlertData) => void,
): Promise<boolean> {
  const kind = p.kind ?? 'deadline'
  return showAlert(
    { title: p.title, body: p.body, tag: kind === 'season' ? `alss-season-${p.title}` : deadlineTag(p.id), data: { kind, id: p.id }, actions: deadlineActions(p.time) },
    onAction,
  )
}
