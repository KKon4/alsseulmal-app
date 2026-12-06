/**
 * 기기 알림과 같은 내용·버튼을 앱 안에 보여 주는 미리보기 (기한 화면 · 설정 › 알림).
 * 버튼은 실제 알림 액션과 같은 코드를 탄다 (lib/desktop.ts handleAlertAction).
 * 기한 알림: 지금 확인 · 30분 뒤 · 내일 09:00 / 학습 알림(옵션 모듈 O1): 지금 풀기 · 30분 뒤 · 내일 09:00
 */
export function NotificationPreview({
  title,
  body,
  actions,
  note,
  label = '알쓸말 · 기기 알림 미리보기',
  onAction,
  onClose,
}: {
  title: string
  body: string
  actions: { action: string; title: string }[]
  note?: string
  label?: string
  onAction: (action: string) => void
  onClose?: () => void
}) {
  return (
    <div className="np-wrap">
      <div className="noti-preview" role="status" aria-label="기기 알림 미리보기" id="notiPreview">
        <div className="np-head">
          <span className="ring" aria-hidden="true" data-nt="">
            말
          </span>
          <span>{label}</span>
          {onClose && (
            <button className="np-close" type="button" aria-label="미리보기 닫기" onClick={onClose}>
              ×
            </button>
          )}
        </div>
        <div className="np-title">{title}</div>
        <div className="np-body">{body}</div>
        <div className="np-actions">
          {actions.map((a, i) => (
            <button key={a.action} type="button" className={i === 0 ? 'primary' : ''} data-action={a.action} onClick={() => onAction(a.action)}>
              {a.title}
            </button>
          ))}
        </div>
      </div>
      {note && <div className="np-note">{note}</div>}
    </div>
  )
}
