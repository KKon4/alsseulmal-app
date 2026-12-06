import { useEffect, useRef, type ReactNode } from 'react'
import { CloseIcon } from './Icons'

/** 폰 프레임 안에 뜨는 바텀 시트 / 팝업 (배경 탭·Esc로 닫기) */
export function Sheet({
  title,
  onClose,
  children,
  center,
  id,
}: {
  title: string
  onClose?: () => void
  children: ReactNode
  center?: boolean
  id?: string
}) {
  const ref = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    ref.current?.focus()
    if (!onClose) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className={'sheet-wrap' + (center ? ' center' : '')} onClick={(e) => e.target === e.currentTarget && onClose?.()}>
      <div className="sheet pop" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={ref} id={id}>
        <div className="sheet-head">
          <h3>{title}</h3>
          {onClose && (
            <button className="iconbtn" type="button" aria-label="닫기" onClick={onClose}>
              <CloseIcon />
            </button>
          )}
        </div>
        {children}
      </div>
    </div>
  )
}
