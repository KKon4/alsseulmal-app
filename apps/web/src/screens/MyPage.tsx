import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errMessage, type NotificationOut } from '../api/client'
import { ErrorBox, LoadingDots } from '../components/Card'
import { BackIcon, GearIcon } from '../components/Icons'
import { LoginGate } from '../components/LoginGate'
import { features, o1On } from '../lib/features'
import { labelOf, nativeLabel, orgOf, shortLabel } from '../lib/labels'
import { useMe } from '../lib/useMe'
import { qk } from '../queryClient'
import { useStore } from '../store'
import { i18nOn } from '../lib/i18n'

/**
 * 마이페이지 — 기본 빌드: 내 정보(닉네임·이메일)와 기한·시즌 알림만 (ADR-016: 피벗 전의 조직·학습·레벨은 보이지 않는다).
 * 기능 스위치 `o1` 이 켜진 빌드: 덱 16 ② 그대로 — 아바타·닉네임·레벨, 저장/연속일/채택, 집단별 레벨·인증 퀴즈, 알림.
 */
export function MyPage() {
  const go = useStore((s) => s.go)
  return (
    <section className="screen active" id="mypage">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => go('docs')}>
            <BackIcon />
          </button>
          <h2>마이페이지</h2>
        </div>
        <button className="iconbtn" type="button" aria-label="설정" onClick={() => go('settings')}>
          <GearIcon />
        </button>
      </div>
      <LoginGate screen="mypage">
        <MyBody />
      </LoginGate>
    </section>
  )
}

function MyBody() {
  const s = useStore()
  const { groups, go, openQuiz } = s
  const me = useMe()
  if (me.isLoading) return <LoadingDots label="내 정보 불러오는 중" />
  if (me.isError) return <ErrorBox message={errMessage(me.error)} onRetry={() => me.refetch()} />
  const u = me.data!
  const mainGroup = u.my?.gen || s.me.gen
  const main = u.levels.find((l) => l.group === mainGroup) ?? u.levels[0]
  const toNext = main?.adoptions_to_next ?? null // 서버 계산 (Lv5·인증 전이면 null)
  // 인증 퀴즈를 볼 집단: 내 집단(세대·조직) — 레벨 목록에 없는 것도 (서버에 아직 없으면 화면에서 고른 집단)
  const serverCodes = [u.my?.gen, ...(u.my?.orgs ?? [])].filter((c): c is string => !!c)
  const myCodes = serverCodes.length ? serverCodes : [s.me.gen, ...s.me.orgs]
  const codes = Array.from(new Set([...myCodes, ...u.levels.map((l) => l.group)]))
  const o1 = o1On(s.o1) // 조직 말 학습(옵션 모듈)이 열린 빌드에서만 조직·학습·레벨을 보여 준다
  const community = o1 && features.community // ADR-011: 레벨·채택·질문함·검증은 커뮤니티 스위치가 켜졌을 때만
  const orgCode = u.my?.orgs?.[0] || orgOf(s.me)
  const orgLabel = orgCode ? shortLabel(labelOf(groups, orgCode)) : '우리 조직'

  return (
    <div className="stack">
      <div className="card">
        <div className="who" style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div className="avatar" style={{ width: 56, height: 56, fontSize: 22 }} aria-hidden="true">
            {(u.nickname || '?').slice(0, 1)}
          </div>
          <div style={{ minWidth: 0 }}>
            <div className="ink" style={{ fontSize: 18, fontWeight: 900 }} id="myNick">
              {u.nickname}
            </div>
            <div className="small muted" id="mySub">
              {!o1
                ? (u.email ?? '')
                : community
                  ? main
                    ? nativeLabel(groups, main.group, main.level)
                    : `${shortLabel(labelOf(groups, mainGroup))} 네이티브 Lv.0 · 인증 전`
                  : `${orgLabel} 온보딩 중 · 연속 ${u.stats.streak}일`}
            </div>
            {!u.email_verified && <span className="tag danger" style={{ marginTop: 4 }}>이메일 인증 전</span>}
          </div>
        </div>
        {o1 && (
          <div className="stats" style={{ marginTop: 14, gridTemplateColumns: community ? undefined : 'repeat(2, 1fr)' }}>
            <div>
              <b>{u.stats.saved}</b>
              <span>저장</span>
            </div>
            <div>
              <b>{u.stats.streak}</b>
              <span>연속일</span>
            </div>
            {community && (
              <div>
                <b>{u.stats.adopted}</b>
                <span>채택</span>
              </div>
            )}
          </div>
        )}
        {community && toNext !== null && (
          <p className="small muted" style={{ marginTop: 10 }}>
            다음 레벨까지 채택 {toNext}개
          </p>
        )}
      </div>

      {community && codes.length > 0 && (
        <div className="list" aria-label="집단별 레벨">
          {codes.map((code) => {
            const l = u.levels.find((x) => x.group === code)
            const suspended = l?.suspended_until && new Date(l.suspended_until) > new Date()
            return (
              <div className="item" key={code}>
                <span>
                  {shortLabel(labelOf(groups, code))} <span className="small muted">Lv.{l?.level ?? 0} · {l?.points ?? 0}점</span>
                </span>
                <span className="row" style={{ gap: 6, flexWrap: 'nowrap' }}>
                  {suspended ? (
                    <span className="tag danger">답변 정지</span>
                  ) : l?.certified ? (
                    <span className="tag teal">인증됨</span>
                  ) : (
                    <button className="btn" type="button" style={{ minHeight: 44 }} onClick={() => openQuiz(code)}>
                      인증 퀴즈
                    </button>
                  )}
                </span>
              </div>
            )
          })}
        </div>
      )}

      {o1 && (
        <div className="list">
          {community ? (
            <>
              <button className="item" type="button" onClick={() => go('inbox')}>
                <span>질문함</span>
                <span className="v">내 질문 · 받은 질문 ›</span>
              </button>
              <button className="item" type="button" onClick={() => go('admin-verify')}>
                <span>단어 검증</span>
                <span className="v">내 집단 후보 ›</span>
              </button>
            </>
          ) : (
            <>
              <button className="item" type="button" onClick={() => go('onboarding-1')}>
                <span>우리 조직</span>
                <span className="v">{orgLabel} ›</span>
              </button>
              <button className="item" type="button" onClick={() => go('learn')}>
                <span>오늘의 학습</span>
                <span className="v">카드 복습 ›</span>
              </button>
            </>
          )}
        </div>
      )}

      <Notifications o1={o1} />
    </div>
  )
}

/** 기본 빌드에서 보여 줄 알림 — 기한·시즌. 학습·질문 답변·녹음 전사 알림은 조직 말 학습(옵션 모듈)의 것이다 */
const DOC_KINDS = ['deadline', 'season']

function Notifications({ o1 }: { o1: boolean }) {
  const qc = useQueryClient()
  const openQuestion = useStore((s) => s.openQuestion)
  const n = useQuery({ queryKey: qk.notifications, queryFn: api.notifications })
  const open = async (it: NotificationOut) => {
    if (!it.read) {
      qc.setQueryData<NotificationOut[]>(qk.notifications, (old) => old?.map((x) => (x.id === it.id ? { ...x, read: true } : x)))
      api.readNotification(it.id).catch(() => undefined)
    }
    const qid = typeof it.ref?.question_id === 'number' ? it.ref.question_id : null
    if (qid && o1) openQuestion(qid)
  }
  const list = n.data && (o1 ? n.data : n.data.filter((it) => DOC_KINDS.includes(it.kind)))
  return (
    <div className="card" aria-labelledby="notiTitle">
      <span className="label ko" id="notiTitle">
        알림
      </span>
      {n.isLoading && <LoadingDots label="알림 불러오는 중" />}
      {n.isError && <ErrorBox message={errMessage(n.error)} onRetry={() => n.refetch()} />}
      {list && !list.length && <div className="empty">새 알림이 없어요.</div>}
      {list && list.length > 0 && (
        <div className="notis" id="notis">
          {list.map((it) => (
            <button key={it.id} type="button" className={'noti' + (it.read ? '' : ' unread')} onClick={() => open(it)}>
              <span>{it.body}</span>
              <span className="small muted">
                {it.read ? '' : <span>새 알림</span>}
                {it.read ? '' : ' · '}
                {new Date(it.created_at).toLocaleString(i18nOn() ? 'en-US' : 'ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
