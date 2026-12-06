import { useEffect, useRef, useState, type ClipboardEvent, type FormEvent } from 'react'
import { o1On } from '../lib/features'
import { useStore } from '../store'
import { CameraIcon, SearchIcon } from './Icons'

const WORD_MAX = 40 // 이 길이까지는 '말'(용어 찾기), 넘으면 '서류 내용'
const PREFILL_MAX = 4000

/**
 * 빠른 입력 팔레트 — 어느 화면에서든 Ctrl/⌘+K 또는 "/" 로 뜬다.
 * 역공학 과제(Todoist 퀵애드의 전역 단축키·prefill, benchmark/todoist 8절)에서 만든 퀵 룩업을
 * 11주차 피벗(ADR-015)에서 "서류 넣기"(R1)의 전역 진입점으로 넓혔다:
 *  · 긴 글(붙여넣은 서류 내용·드래그해 둔 글) → 서류 넣기로 가서 바로 점검
 *  · 짧은 말 → 용어 찾기 — 서류 용어 사전과 지금 보는 서류에서 (ADR-016)
 * 팔레트는 미리 마운트돼 있어 체감 지연이 없다.
 */
export function QuickEntry() {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const inputRef = useRef<HTMLInputElement | null>(null)
  const s = useStore()

  const openWith = () => {
    let sel = ''
    try {
      sel = window.getSelection?.()?.toString().trim() ?? ''
    } catch {
      /* */
    }
    setQ(sel.slice(0, PREFILL_MAX))
    setOpen(true)
    setTimeout(() => inputRef.current?.focus(), 0)
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null
      const typing = !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (open) setOpen(false)
        else openWith()
      } else if (!typing && !open && e.key === '/') {
        e.preventDefault()
        openWith()
      } else if (open && e.key === 'Escape') {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const isDoc = (t: string) => t.length > WORD_MAX || t.includes('\n')
  const toDoc = (text: string) => {
    setOpen(false)
    s.openDocNew('palette', text.trim() ? { text: text.trim(), source: 'paste', auto: true } : undefined)
  }
  // 짧은 말 = 용어 찾기: 서류 용어 사전과 지금 보는 서류에서 찾는다 (ADR-016)
  const toWord = (text: string) => {
    s.setTermQuery(text)
    setOpen(false)
    s.go('terms')
  }
  const submit = (text: string) => {
    const t = text.trim()
    if (!t) {
      toDoc('')
      return
    }
    if (isDoc(t)) toDoc(t)
    else toWord(t)
  }
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    submit(q)
  }
  // 여러 줄을 붙여넣으면 한 줄 입력칸이 줄바꿈을 지운다 → 붙여넣는 순간 서류 넣기로 보낸다
  const onPaste = (e: ClipboardEvent<HTMLInputElement>) => {
    const text = e.clipboardData.getData('text')
    if (text.includes('\n') || text.length > 200) {
      e.preventDefault()
      toDoc(text.slice(0, 60_000))
    }
  }
  if (!open) return null
  const t = q.trim()
  return (
    <div className="qlk-wrap" onClick={(e) => e.target === e.currentTarget && setOpen(false)}>
      <div className="qlk" role="dialog" aria-modal="true" aria-label="빠른 입력 창" id="quickEntry">
        <form className="search" role="search" onSubmit={onSubmit}>
          <SearchIcon />
          <input
            id="quickEntryInput"
            ref={inputRef}
            value={q}
            maxLength={PREFILL_MAX}
            onChange={(e) => setQ(e.target.value)}
            onPaste={onPaste}
            placeholder="서류 내용을 붙여넣거나, 서류에서 본 모르는 말을 입력 · Enter"
            autoComplete="off"
            aria-label="빠른 입력"
          />
        </form>
        <div className="qlk-actions">
          <button type="button" className="btn primary sm" id="qlkAddDoc" onClick={() => toDoc(t)}>
            <CameraIcon />
            <span>{t && isDoc(t) ? '이 내용으로 서류 점검' : '서류 넣기 (촬영·붙여넣기·말로)'}</span>
          </button>
          {t && !isDoc(t) && (
            <button type="button" className="btn sm" onClick={() => toWord(t)}>
              “{t}” 용어 찾기
            </button>
          )}
        </div>
        <div className="qlk-hint">
          어디서든 <kbd>Ctrl</kbd>+<kbd>K</kbd> 또는 <kbd>/</kbd> · 드래그해 둔 글이 자동으로 들어와요 · 긴 글은 서류 점검, 짧은 말은 용어 찾기 · <kbd>Esc</kbd> 닫기
        </div>
        {o1On(s.o1) && s.recentLookups.length > 0 && (
          <div className="qlk-chips" aria-label="최근 찾은 말">
            {s.recentLookups.slice(0, 6).map((r) => (
              <button
                key={r}
                type="button"
                className="qlk-chip"
                onClick={() => {
                  // 조직 말 학습(옵션 모듈)에서 찾았던 말은 그 찾기 화면으로
                  s.setLookupQuery(r)
                  s.submitLookup(r)
                  setOpen(false)
                  s.openTerms('lookup')
                }}
              >
                {r}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
