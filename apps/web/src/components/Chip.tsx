import type { ReactNode } from 'react'

export function Chip({
  on,
  lg,
  radio,
  nt,
  onClick,
  children,
}: {
  on?: boolean
  lg?: boolean
  radio?: boolean // 단일 선택이면 radio(aria-checked), 다중 선택이면 토글(aria-pressed)
  /** 화면 언어가 바뀌어도 옮기지 않는 이름 (언어 이름: 한국어 · English …) */
  nt?: boolean
  onClick?: () => void
  children: ReactNode
}) {
  return (
    <button
      className={'chip' + (lg ? ' lg' : '') + (on ? ' on' : '')}
      type="button"
      data-nt={nt ? '' : undefined}
      role={radio ? 'radio' : undefined}
      aria-checked={radio ? !!on : undefined}
      aria-pressed={radio ? undefined : !!on}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

/** 단일 선택 칩 그룹 */
export function ChipsSingle({
  options,
  value,
  onChange,
  name,
  allowEmpty,
  nt,
  lg = true,
  label,
}: {
  options: { code: string; label: string }[]
  value: string
  onChange: (code: string) => void
  name: string
  /** 고른 칩을 다시 누르면 해제 (선택 항목) */
  allowEmpty?: boolean
  /** 이름을 옮기지 않는다 (언어 이름) */
  nt?: boolean
  lg?: boolean
  /** 그룹의 이름 (보조 기술용) */
  label?: string
}) {
  return (
    <div className="chips" data-group={name} role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <Chip key={o.code} lg={lg} radio nt={nt} on={value === o.code} onClick={() => onChange(allowEmpty && value === o.code ? '' : o.code)}>
          {o.label}
        </Chip>
      ))}
    </div>
  )
}

/** 다중 선택 칩 그룹 — 마지막 하나는 해제되지 않는다 (프로토타입 동작). allowEmpty면 전부 해제 가능 */
export function ChipsMulti({
  options,
  value,
  onChange,
  name,
  allowEmpty,
}: {
  options: { code: string; label: string }[]
  value: string[]
  onChange: (codes: string[]) => void
  name: string
  allowEmpty?: boolean
}) {
  const toggle = (code: string) => {
    const on = value.includes(code)
    if (on && value.length === 1 && !allowEmpty) return
    onChange(on ? value.filter((c) => c !== code) : options.map((o) => o.code).filter((c) => c === code || value.includes(c)))
  }
  return (
    <div className="chips" data-group={name}>
      {options.map((o) => (
        <Chip key={o.code} lg on={value.includes(o.code)} onClick={() => toggle(o.code)}>
          {o.label}
        </Chip>
      ))}
    </div>
  )
}
