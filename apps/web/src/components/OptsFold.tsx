import { useState, type ReactNode } from 'react'

/**
 * 기본값이 있는 선택(설명 언어·수준, 서류 넣기에서는 문서 종류도)은 한 줄로 접어 두고 바꿀 때만 편다.
 * 접힌 줄에 지금 값이 보인다 — 바꿀 일이 없으면 읽고 지나가면 된다.
 */
export function OptsFold({ id, label, summary, children }: { id: string; label: string; summary: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button className="acc foldbtn opts" type="button" id={id} aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>
          {label} <b>{summary}</b>
        </span>
        <span className="chev" aria-hidden="true">
          ▾
        </span>
      </button>
      {open && <div className="stack optbody">{children}</div>}
    </>
  )
}
