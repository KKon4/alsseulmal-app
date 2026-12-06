import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, errMessage, type DocLang, type DocLevel, type MeOut, type NotifyPatch, type NotifySettings, type Segment } from '../api/client'
import { ChipsSingle } from '../components/Chip'
import { NotificationPreview } from '../components/NotificationPreview'
import { PricingSheet } from '../components/Sheets'
import { handleAction, handleAlertAction } from '../lib/desktop'
import { LANGS, LEVELS, SEGMENTS, track } from '../lib/docs'
import { deadlineActions, LEARN_ACTIONS, learnNotificationText, osPermission, registerSw, requestOsPermission, showDeadlineNotification, showLearnNotification, type OsPermission } from '../lib/osNotify'
import { features, o1On } from '../lib/features'
import { joinLabels, labelOf, myGroups, NO_FOREIGN } from '../lib/labels'
import { useMe } from '../lib/useMe'
import { qk } from '../queryClient'
import { useStore } from '../store'
import { i18nOn } from '../lib/i18n'

// 로딩 전 기본값 (서버 기본과 같음)
const DEFAULT_NOTIFY: NotifySettings = {
  learn: true,
  learn_time: '09:00',
  transcribe: true,
  answer: true,
  os: false,
  snooze_until: null,
  deadline: true,
  deadline_time: '09:00',
  season: true,
}
// 기한이 아직 없을 때 미리보기에 쓰는 예시 문구
const SAMPLE_ALERT = { title: '전입신고 D-3 · 11/28까지', body: '주민센터 또는 정부24 · 특약 ③ 기준' }

/**
 * 설정 (11주차 피벗, ADR-015): 읽는 서류(세그먼트) · 설명 언어·수준 · 알림(기한·시즌·기기) · 원문 저장 ·
 * 요금 안내[추정] · 내 정보 · 로그아웃 · (기능 스위치 `o1` 이 켜진 빌드에서만) 옵션 모듈 O1 — 조직 말 학습
 */
export function Settings() {
  const qc = useQueryClient()
  const s = useStore()
  const { groups, me, you, go, tokens, showToast, hideExplicit, setHideExplicit } = s
  const authed = !!tokens
  const user = useMe().data
  const [notiOpen, setNotiOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [timeDraft, setTimeDraft] = useState<{ key: 'deadline_time' | 'learn_time'; v: string } | null>(null) // blur 때 한 번만 저장
  const [pricing, setPricing] = useState(false)
  const youCodes = [...you.orgs, you.gen].filter(Boolean)
  const youText =
    (youCodes.length ? joinLabels(groups, youCodes) : '없음 (선택)') + (features.foreign && you.lang !== NO_FOREIGN ? ` · ${labelOf(groups, you.lang)}` : '')
  const notify = { ...DEFAULT_NOTIFY, ...(user?.notify ?? {}) }
  const saveOriginal = !!user?.save_original
  // 기기(OS) 알림 — 역공학 과제(Todoist 리마인더 알림·스누즈)에서 만든 것을 기한 알림에 그대로 쓴다
  const [perm, setPerm] = useState<OsPermission>(() => osPermission())
  const [preview, setPreview] = useState<'deadline' | 'learn' | null>(null)
  const o1 = o1On(s.o1) && s.onboarded
  const deadlines = useQuery({ queryKey: qk.deadlines, queryFn: api.deadlines, enabled: authed }).data
  const home = useQuery({ queryKey: qk.learnHome, queryFn: api.learnHome, enabled: authed && o1 })
  const osOn = !!notify.os && perm === 'granted'
  const permText = perm === 'unsupported' ? '이 브라우저는 미지원' : perm === 'denied' ? '브라우저에서 차단됨' : osOn ? '켜짐' : '권한 요청 필요'
  const snoozeAt = notify.snooze_until ? new Date(notify.snooze_until) : null
  const snoozeText = snoozeAt && !Number.isNaN(snoozeAt.getTime()) && snoozeAt.getTime() > Date.now() ? snoozeAt.toLocaleTimeString(i18nOn() ? 'en-US' : 'ko-KR', { hour: '2-digit', minute: '2-digit' }) : ''
  const alertText = deadlines?.preview ?? { ...SAMPLE_ALERT, deadline_id: null }
  const learnText = learnNotificationText({ due: home.data?.due ?? 0, word: home.data?.word?.surface, meaning: home.data?.word?.meaning })

  const patch = async (body: { save_original?: boolean; notify?: NotifyPatch }) => {
    if (!authed) {
      s.requireLogin('settings')
      return
    }
    setBusy(true)
    // 낙관적 반영
    const prev = qc.getQueryData<MeOut>(qk.me)
    if (prev)
      qc.setQueryData<MeOut>(qk.me, {
        ...prev,
        ...(body.save_original !== undefined ? { save_original: body.save_original } : {}),
        ...(body.notify ? { notify: { ...prev.notify, ...(body.notify as Partial<NotifySettings>) } } : {}),
      })
    try {
      const u = await api.patchSettings(body)
      qc.setQueryData(qk.me, u)
      if (body.notify) void qc.invalidateQueries({ queryKey: qk.deadlines })
    } catch (e) {
      if (prev) qc.setQueryData(qk.me, prev)
      showToast(errMessage(e))
    } finally {
      setBusy(false)
    }
  }
  const saveTime = (key: 'deadline_time' | 'learn_time') => {
    if (timeDraft?.key === key && timeDraft.v && timeDraft.v !== notify[key]) void patch({ notify: { [key]: timeDraft.v } })
    setTimeDraft(null)
  }
  const setSegment = (seg: string) => {
    if (seg !== 'A' && seg !== 'B') return
    s.setSegment(seg as Segment)
    void s.syncDocSettings()
    track('segment_set', { segment: seg, from: 'settings' })
  }
  const setPrefs = (p: { lang?: DocLang; level?: DocLevel }) => {
    s.setDocPrefs(p)
    void s.syncDocSettings()
  }

  const toggleOs = async () => {
    if (osOn) {
      await patch({ notify: { os: false } })
      return
    }
    const p = await requestOsPermission()
    setPerm(p)
    if (p !== 'granted') {
      // 권한이 없어도 앱은 그대로 쓴다 — 상태만 보여 주고 앱 내 알림은 계속 만든다
      showToast(p === 'denied' ? '브라우저 설정에서 알림을 허용해 주세요' : '이 브라우저는 기기 알림을 지원하지 않아요')
      return
    }
    await registerSw()
    await patch({ notify: { os: true } })
    track('os_on', {})
    showToast('기기 알림을 켰어요 · 기한이 다가오면 알려 드릴게요')
  }
  const showPreview = async (kind: 'deadline' | 'learn') => {
    setPreview(kind)
    track('alert_preview', { kind, from: 'settings' })
    if (kind === 'learn') await showLearnNotification({ due: home.data?.due ?? 0, word: home.data?.word?.surface, meaning: home.data?.word?.meaning }, handleAction)
    else await showDeadlineNotification({ id: alertText.deadline_id, title: alertText.title, body: alertText.body, time: notify.deadline_time }, handleAlertAction)
  }
  const time = (key: 'deadline_time' | 'learn_time', id: string, disabled: boolean) => (
    <input
      id={id}
      type="time"
      value={timeDraft?.key === key ? timeDraft.v : notify[key]}
      disabled={disabled}
      style={{ width: 130 }}
      onChange={(e) => setTimeDraft({ key, v: e.target.value })}
      onBlur={() => saveTime(key)}
    />
  )
  const sw = (id: string, checked: boolean, onClick: () => void, disabled = busy) => (
    <button className="switch" type="button" role="switch" aria-checked={checked} aria-labelledby={id} disabled={disabled} onClick={onClick}></button>
  )

  return (
    <section className="screen active" id="settings">
      <div className="appbar">
        <h2>설정</h2>
      </div>

      <span className="label ko">읽는 서류</span>
      <div className="card" style={{ marginTop: 6 }}>
        <ChipsSingle name="segment" label="읽는 서류" options={SEGMENTS.map((g) => ({ code: g.code, label: g.label }))} value={s.segment} onChange={setSegment} />
        <p className="small muted" style={{ marginTop: 6 }}>
          {s.segment === 'B' ? '일·사업: 이번 달(30일) 처리할 기한과 신고·납부 시즌 일정을 보여 드려요.' : '집 계약: 이번 주(7일) 처리할 기한을 먼저 보여 드려요.'}
        </p>
        <div className="stack" style={{ marginTop: 10 }}>
          <span className="small ink" style={{ fontWeight: 700 }}>
            설명 언어 · 수준
          </span>
          <ChipsSingle name="doc-lang" label="설명 언어" nt options={LANGS} value={s.docLang} onChange={(l) => setPrefs({ lang: l as DocLang })} />
          <ChipsSingle name="doc-level" label="설명 수준" options={LEVELS} value={s.docLevel} onChange={(l) => setPrefs({ level: l as DocLevel })} />
        </div>
      </div>

      <div className="list" style={{ marginTop: 14 }}>
        <button className="item" type="button" aria-expanded={notiOpen} aria-controls="notiPanel" onClick={() => (authed ? setNotiOpen(!notiOpen) : s.requireLogin('settings'))}>
          <span>알림</span>
          <span className="v">{authed ? (notify.deadline ? `기한 ${notify.deadline_time}` : '기한 알림 꺼짐') : '로그인 후'} ›</span>
        </button>
        {notiOpen && authed && (
          <div className="subpanel" id="notiPanel">
            <div className="item">
              <span id="lblNotiDeadline">기한 알림 (D-7 · D-3 · D-1 · 당일)</span>
              {sw('lblNotiDeadline', notify.deadline, () => void patch({ notify: { deadline: !notify.deadline } }))}
            </div>
            <div className="item">
              <label htmlFor="notiDeadlineTime">알림 시각</label>
              {time('deadline_time', 'notiDeadlineTime', !notify.deadline)}
            </div>
            <div className="item">
              <span id="lblNotiSeason">시즌 알림 (일·사업 · 신고·납부 시즌)</span>
              {sw('lblNotiSeason', notify.season, () => void patch({ notify: { season: !notify.season } }))}
            </div>
            <div className="item">
              <span id="lblNotiOs">기기 알림 (OS)</span>
              <span className="row" style={{ gap: 8 }}>
                <span className="small muted" id="osPermText">
                  {permText}
                </span>
                {sw('lblNotiOs', osOn, () => void toggleOs(), busy || perm === 'unsupported')}
              </span>
            </div>
            <div className="item">
              <span>알림 미리보기</span>
              <button className="btn sm" type="button" id="btnNotiPreview" onClick={() => void showPreview('deadline')}>
                미리보기
              </button>
            </div>
            {preview === 'deadline' && (
              <NotificationPreview
                title={alertText.title}
                body={alertText.body}
                actions={deadlineActions(notify.deadline_time)}
                note={`${osOn ? '기기에도 같은 알림을 보냈어요. ' : ''}버튼은 실제 알림과 똑같이 동작해요 — 스누즈는 서버에 저장돼 어느 기기에서든 같아요. 기기 알림은 앱이 열려 있을 때 와요.`}
                onAction={(a) => {
                  setPreview(null)
                  void handleAlertAction(a, { kind: 'deadline', id: alertText.deadline_id }, 'preview')
                }}
                onClose={() => setPreview(null)}
              />
            )}
            {o1 && (
              <>
                <div className="item">
                  <span id="lblNotiLearn">학습 알림 (용어)</span>
                  {sw('lblNotiLearn', notify.learn, () => void patch({ notify: { learn: !notify.learn } }))}
                </div>
                <div className="item">
                  <label htmlFor="notiTime">학습 시간</label>
                  {time('learn_time', 'notiTime', !notify.learn)}
                </div>
                <div className="item">
                  <span>학습 알림 미리보기</span>
                  <button className="btn sm" type="button" id="btnLearnPreview" onClick={() => void showPreview('learn')}>
                    미리보기
                  </button>
                </div>
                {snoozeText && (
                  <div className="item">
                    <span>학습 알림 스누즈 중 · {snoozeText}까지</span>
                    <button className="linkbtn" type="button" onClick={() => void patch({ notify: { snooze_until: '' } })}>
                      해제
                    </button>
                  </div>
                )}
                {preview === 'learn' && (
                  <NotificationPreview
                    title={learnText.title}
                    body={learnText.body}
                    actions={LEARN_ACTIONS}
                    label="알쓸말 · 지금"
                    note="기기에도 같은 알림을 보냈어요. 버튼은 실제 알림과 똑같이 동작해요 — 스누즈는 서버에 저장돼 어느 기기에서든 같아요."
                    onAction={(a) => {
                      setPreview(null)
                      void handleAction(a as (typeof LEARN_ACTIONS)[number]['action'])
                    }}
                    onClose={() => setPreview(null)}
                  />
                )}
              </>
            )}
            <div className="item" hidden={!features.voice}>
              <span id="lblNotiStt">녹음 전사 완료</span>
              {sw('lblNotiStt', notify.transcribe, () => void patch({ notify: { transcribe: !notify.transcribe } }))}
            </div>
            <div className="item" hidden={!features.community}>
              <span id="lblNotiAns">질문 답변 도착</span>
              {sw('lblNotiAns', notify.answer, () => void patch({ notify: { answer: !notify.answer } }))}
            </div>
          </div>
        )}
        <div className="item">
          <span id="lblSaveOriginal">원문 저장</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <span className="v">{saveOriginal ? '켬' : '끔'}</span>
            <button
              className="switch"
              type="button"
              role="switch"
              aria-checked={saveOriginal}
              aria-labelledby="lblSaveOriginal"
              id="swSaveOriginal"
              disabled={busy}
              onClick={() => void patch({ save_original: !saveOriginal })}
            ></button>
          </span>
        </div>
        <button className="item" type="button" id="btnPricing" onClick={() => setPricing(true)}>
          <span>요금 안내</span>
          <span className="v">지금은 무료 · 예상 가격 보기 ›</span>
        </button>
        {features.o1 && (
        <div className="item">
          <span id="lblO1">조직 말 학습 (옵션 모듈)</span>
          <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
            <span className="v">{s.o1 ? '켬' : '끔'}</span>
            <button className="switch" type="button" role="switch" aria-checked={s.o1} aria-labelledby="lblO1" id="swO1" onClick={() => s.setO1(!s.o1)}></button>
          </span>
        </div>
        )}
        {o1On(s.o1) && (
          <>
            <button className="item" type="button" onClick={() => go('onboarding-1')}>
              <span>우리 조직</span>
              <span className="v">{s.onboarded ? joinLabels(groups, myGroups(me)) : '아직 안 고름'} ›</span>
            </button>
            <button className="item" type="button" onClick={() => go('onboarding-2')}>
              <span>이전 조직·세대 (비교)</span>
              <span className="v">{youText} ›</span>
            </button>
            <div className="item">
              <span id="lblHideExplicit">수위 높은 표현 가리기</span>
              <span className="row" style={{ gap: 8, flexWrap: 'nowrap' }}>
                <span className="v">{hideExplicit ? '켬' : '끔'}</span>
                <button className="switch" type="button" role="switch" aria-checked={hideExplicit} aria-labelledby="lblHideExplicit" id="swHideExplicit" onClick={() => setHideExplicit(!hideExplicit)}></button>
              </span>
            </div>
          </>
        )}
        <button className="item" type="button" onClick={() => (authed ? go('mypage') : s.requireLogin('mypage'))}>
          <span>내 정보</span>
          <span className="v">{user ? (user.email ?? user.nickname) : '로그인 후'} ›</span>
        </button>
        <button className="item" type="button" onClick={() => showToast('문의·FAQ·약관 페이지는 준비 중이에요')}>
          <span>문의 · FAQ · 약관</span>
          <span className="v">›</span>
        </button>
        {authed ? (
          <>
            <button className="item danger" type="button" id="btnLogout" onClick={() => s.logout()}>
              <span>로그아웃</span>
              <span></span>
            </button>
            <button className="item danger" type="button" onClick={() => showToast('회원 탈퇴는 준비 중이에요. 문의로 요청해 주세요')}>
              <span>회원 탈퇴</span>
              <span></span>
            </button>
          </>
        ) : (
          <button className="item" type="button" onClick={() => s.requireLogin('settings', '로그인하면 설정을 저장할 수 있어요')}>
            <span>로그인 · 회원가입</span>
            <span className="v">›</span>
          </button>
        )}
      </div>
      <p className="small muted" style={{ marginTop: 12 }}>
        원문 저장은 기본으로 꺼져 있어요. 꺼져 있으면 서류 원문과 발췌는 서버에 남기지 않고 점검 결과(확인할 곳·기한·근거)만 남겨요 — 발췌는 서류를 넣은 이 기기에만 보관해요. 켜면 원문과 발췌가 서버에
        함께 저장돼 다른 기기에서도 원문 대조를 볼 수 있어요. 문서를 지우면 확인할 곳과 기한도 함께 지워져요.
      </p>
      <p className="small muted" style={{ marginTop: 8 }}>
        알쓸말은 정보를 쉽게 풀어 주는 서비스이며 전문 자문·대행이 아니에요. 규칙과 근거는 전문가 검수 전이에요.
      </p>
      {pricing && <PricingSheet onClose={() => setPricing(false)} />}
    </section>
  )
}
