// 기기 통합 한 묶음 — 역공학 과제(Todoist 데스크톱, benchmark/todoist 5·6·8절)에서 만든 구조를
// 11주차 피벗(ADR-015)에서 핵심 제품 R3(기한 카드·알림)로 옮겼다. 코드는 그대로, 의미만 바뀐다.
//  · 배지 = 처리할 기한 수 (임차인: 이번 주 / 사업주: 이번 달) — 탭 제목 + 앱 아이콘 + '기한' 탭. 숫자 하나의 의미
//  · 새 기한 알림이 오면 기기 알림(액션: 지금 확인 · 30분 뒤 · 내일 09:00), 스누즈는 서버에 저장
//  · 포커스·온라인 복귀 때 재동기화 (Todoist 의 powerMonitor resume → sendRequestSync) — D-day 를 다시 센다
//  · 바로가기(?go=) · 알림 액션(?action=) 딥링크
//  · 옵션 모듈 O1 의 학습 알림(지금 풀기)은 같은 길로 계속 온다
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { api, errMessage, type NotificationOut } from '../api/client'
import { qk, queryClient } from '../queryClient'
import { TERMS_SCREENS, useStore, type Screen } from '../store'
import { applyBadge } from './badge'
import { track } from './docs'
import { o1On } from './features'
import { osPermission, registerSw, showAlert, showDeadlineNotification, showLearnNotification, snoozeUntil, type AlertData, type AlertKind, type LearnAction } from './osNotify'
import { load, save } from './storage'
import { useMe } from './useMe'

const SEEN_KEY = 'alss-noti-seen'
const VISIT_KEY = 'alss-visit-day'
const GO: Screen[] = ['docs', 'deadlines', 'doc-new', 'terms', 'lookup', 'learn', 'dictionary']
const LEARN: LearnAction[] = ['start', 'snooze30', 'tomorrow']
const KINDS: AlertKind[] = ['deadline', 'season', 'learn']
const FRESH_MS = 12 * 3600_000

const notifyOf = () => queryClient.getQueryData<{ notify?: { learn_time?: string; deadline_time?: string } }>(qk.me)?.notify

/** 학습 알림 액션 (옵션 모듈 O1): 지금 풀기 → 학습 화면, 스누즈 → 서버에 snooze_until 저장 */
export async function handleAction(a: LearnAction) {
  const s = useStore.getState()
  if (!LEARN.includes(a)) return
  if (a === 'start') {
    s.openTerms('learn')
    return
  }
  if (!s.tokens) return
  const learnTime = notifyOf()?.learn_time ?? '09:00'
  const until = snoozeUntil(a, learnTime)
  if (!until) return
  try {
    const u = await api.patchSettings({ notify: { snooze_until: until } })
    queryClient.setQueryData(qk.me, u)
    s.showToast(a === 'snooze30' ? '30분 뒤에 다시 알릴게요' : `내일 ${learnTime}에 다시 알릴게요`)
  } catch (e) {
    s.showToast(errMessage(e))
  }
}

/**
 * 알림 액션 한 곳 (기기 알림 · 서비스 워커 메시지 · ?action= 딥링크 · 미리보기 버튼이 모두 여기로 온다).
 * 기한: 지금 확인 → 그 카드로, 30분 뒤·내일 → 그 기한의 스누즈를 서버에 저장 (상태의 주인은 서버 — 기기마다 어긋나지 않게)
 */
export async function handleAlertAction(action: string, data: AlertData, source: 'os' | 'preview' = 'os') {
  const s = useStore.getState()
  if (data.kind === 'learn') return handleAction(action as LearnAction)
  track('alert_action', { action, kind: data.kind, source }) // 미리보기에서 누른 것은 알림 반응률(M-1)에 넣지 않는다
  if (action === 'open' || data.kind === 'season' || data.id == null) {
    s.openDeadline(data.kind === 'deadline' ? (data.id ?? null) : null)
    return
  }
  if (!s.tokens || (action !== 'snooze30' && action !== 'tomorrow')) return
  const time = notifyOf()?.deadline_time ?? '09:00'
  const until = snoozeUntil(action, time)
  if (!until) return
  try {
    await api.patchDeadline(data.id, { snooze_until: until })
    await queryClient.invalidateQueries({ queryKey: qk.deadlines })
    s.showToast(action === 'snooze30' ? '30분 뒤에 다시 알릴게요' : `내일 ${time}에 다시 알릴게요`)
  } catch (e) {
    s.showToast(errMessage(e))
  }
}

/** 주소의 ?go=화면 · ?action=알림액션(&kind=&id=) 을 한 번 처리한다 (앱 바로가기·서비스 워커가 새 창을 열 때) */
export function consumeUrlIntents(search = window.location.search) {
  const q = new URLSearchParams(search)
  const go = q.get('go') as Screen | null
  const action = q.get('action')
  const s = useStore.getState()
  if (go && GO.includes(go)) {
    if (go === 'doc-new') s.openDocNew('shortcut')
    else if (go === 'deadlines') s.openDeadline(null)
    else if (TERMS_SCREENS.includes(go)) s.openTerms(go)
    else s.go(go)
  }
  if (action) {
    const kind = (q.get('kind') ?? (LEARN.includes(action as LearnAction) && action !== 'snooze30' && action !== 'tomorrow' ? 'learn' : 'deadline')) as AlertKind
    const id = Number(q.get('id'))
    void handleAlertAction(action, { kind: KINDS.includes(kind) ? kind : 'deadline', id: Number.isFinite(id) && id > 0 ? id : null })
  }
}

export function useDesktopIntegration() {
  const authed = useStore((s) => !!s.tokens)
  const o1Open = useStore((s) => o1On(s.o1)) // 조직 말 학습(옵션 모듈)이 열린 빌드인가
  const o1 = useStore((s) => o1On(s.o1) && s.onboarded)
  const segment = useStore((s) => s.segment)
  const qc = useQueryClient()
  const me = useMe().data
  const osOn = !!me?.notify?.os
  const sync = { enabled: authed, refetchOnWindowFocus: true, refetchOnReconnect: true }
  const deadlines = useQuery({ queryKey: qk.deadlines, queryFn: api.deadlines, ...sync })
  const home = useQuery({ queryKey: qk.learnHome, queryFn: api.learnHome, ...sync, enabled: authed && o1 })
  const notis = useQuery({ queryKey: qk.notifications, queryFn: api.notifications, ...sync, refetchInterval: 60_000 })
  const count = deadlines.data?.count
  const due = home.data?.due
  const word = home.data?.word

  // 배지 = 처리할 기한 수
  useEffect(() => {
    if (!authed) applyBadge(0)
    else if (typeof count === 'number') applyBadge(count)
  }, [authed, count])

  // 방문 계측 — 하루 한 번 (배지를 본 사용자의 7일 재방문, M-2)
  useEffect(() => {
    if (authed && typeof count !== 'number') return
    const day = new Date().toISOString().slice(0, 10)
    if (load<string>(VISIT_KEY, '') === day) return
    save(VISIT_KEY, day)
    track('visit', { badge: count ?? 0, segment: segment || null, o1 })
  }, [authed, count, segment, o1])

  // 서비스 워커 · 딥링크 · 서비스 워커에서 오는 액션
  useEffect(() => {
    void registerSw()
    consumeUrlIntents()
    const sw = typeof navigator !== 'undefined' ? navigator.serviceWorker : undefined
    const onMsg = (e: MessageEvent) => {
      const d = e.data as { type?: string; action?: string; data?: AlertData } | null
      if (d?.type === 'alss-action' && d.action) void handleAlertAction(d.action, d.data?.kind ? d.data : { kind: 'learn' })
    }
    sw?.addEventListener('message', onMsg)
    return () => sw?.removeEventListener('message', onMsg)
  }, [])

  // 포커스·온라인 복귀 → 재동기화 (D-day 를 다시 세고 새 알림을 확인한다)
  useEffect(() => {
    const resync = () => {
      if (document.visibilityState !== 'visible') return
      void qc.invalidateQueries({ queryKey: qk.deadlines })
      void qc.invalidateQueries({ queryKey: qk.learnHome })
      void qc.invalidateQueries({ queryKey: qk.notifications })
    }
    document.addEventListener('visibilitychange', resync)
    window.addEventListener('online', resync)
    return () => {
      document.removeEventListener('visibilitychange', resync)
      window.removeEventListener('online', resync)
    }
  }, [qc])

  // 새 알림 → 기기 알림 (켜 두었고 권한이 있을 때만, 12시간 안의 것만, 한 번만). 권한이 없으면 앱 내 알림만 남는다
  const seen = useRef(load<number>(SEEN_KEY, 0))
  useEffect(() => {
    const list = notis.data
    if (!list || !osOn || osPermission() !== 'granted') return
    const fresh = list.filter((n: NotificationOut) => {
      if (!KINDS.includes(n.kind as AlertKind) || n.read || n.id <= seen.current) return false
      if (n.kind === 'learn' && !o1Open) return false // 학습 알림은 옵션 모듈의 것 — 닫힌 빌드에서는 띄우지 않는다 (ADR-016)
      const at = n.created_at ? Date.parse(n.created_at) : NaN
      return !Number.isFinite(at) || Date.now() - at < FRESH_MS
    })
    if (!fresh.length) return
    seen.current = fresh.reduce((a, b) => (a.id > b.id ? a : b)).id
    save(SEEN_KEY, seen.current)
    const time = me?.notify?.deadline_time ?? '09:00'
    for (const n of fresh.slice(0, 3)) {
      const ref = (n.ref ?? {}) as { due?: number; deadline_id?: number; detail?: string }
      if (n.kind === 'learn') {
        void showLearnNotification({ due: typeof ref.due === 'number' ? ref.due : (due ?? 0), word: word?.surface, meaning: word?.meaning }, handleAction)
      } else if (n.kind === 'season') {
        void showAlert(
          { title: n.body, body: ref.detail ?? '', tag: `alss-season-${n.id}`, data: { kind: 'season' }, actions: [{ action: 'open', title: '지금 확인' }] },
          handleAlertAction,
        )
      } else {
        void showDeadlineNotification({ id: ref.deadline_id ?? null, title: n.body, body: ref.detail ?? '', time }, handleAlertAction)
      }
      track('alert_shown', { kind: n.kind })
    }
  }, [notis.data, osOn, due, word, me?.notify?.deadline_time, o1Open])
}
