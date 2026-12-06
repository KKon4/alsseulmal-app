import type { HTMLAttributes, ReactNode } from 'react'

export function Card({ className = '', children, ...rest }: { className?: string; children: ReactNode } & HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={'card ' + className} {...rest}>
      {children}
    </div>
  )
}

export function LoadingDots({ label, style }: { label: string; style?: React.CSSProperties }) {
  return (
    <div className="loadingdots" style={{ width: '100%', ...style }} role="status" aria-label={label}>
      <i></i>
      <i></i>
      <i></i>
    </div>
  )
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="card" role="alert" style={{ marginTop: 12, borderColor: 'var(--danger)' }}>
      <p className="small" style={{ color: 'var(--danger)', fontWeight: 700 }}>
        {message}
      </p>
      {onRetry && (
        <button className="btn full" type="button" style={{ marginTop: 10 }} onClick={onRetry}>
          다시 시도
        </button>
      )}
    </div>
  )
}

/** 빈 상태 */
export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}
