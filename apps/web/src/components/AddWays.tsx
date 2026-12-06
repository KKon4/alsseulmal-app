import { useRef } from 'react'
import type { DocSource } from '../api/client'
import { CameraIcon, FileIcon, MicIcon, PasteIcon } from './Icons'

/**
 * 넣는 방법 4가지 — 문장으로 늘어놓지 않고 따로 누르는 버튼으로 (문서 화면 · 서류 넣기 화면이 같은 것을 쓴다).
 * 리뷰 반영(2026-11-26): "필요한 말은 '서류 넣기' 하나, 입력 방식은 UI로 분리".
 *  · 촬영·사진 / PDF·파일: 누르는 즉시 고르기 창이 뜬다 — 고른 파일을 onFile 로 넘긴다
 *  · 붙여넣기 / 말로 입력: onPaste · onVoice
 */
export function AddWays({
  onFile,
  onPaste,
  onVoice,
  busy,
  listening,
  ids,
}: {
  onFile: (file: File, source: DocSource) => void
  onPaste: () => void
  onVoice: () => void
  busy?: boolean
  listening?: boolean
  /** 서류 넣기 화면의 것이면 버튼에 id 를 붙인다 (btnPhoto · btnFile · btnPaste · btnVoice) */
  ids?: boolean
}) {
  const photoRef = useRef<HTMLInputElement | null>(null)
  const fileRef = useRef<HTMLInputElement | null>(null)
  const pick = (source: DocSource) => (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (f) onFile(f, source)
  }
  return (
    <>
      <div className="ways" role="group" aria-label="넣는 방법">
        <button type="button" className="way" data-way="photo" id={ids ? 'btnPhoto' : undefined} title="서류를 찍거나 찍어 둔 사진을 고릅니다" disabled={busy} onClick={() => photoRef.current?.click()}>
          <CameraIcon />
          <span>촬영·사진</span>
        </button>
        <button type="button" className="way" data-way="file" id={ids ? 'btnFile' : undefined} title="PDF · 글 파일(.txt) · 사진 파일을 고릅니다" disabled={busy} onClick={() => fileRef.current?.click()}>
          <FileIcon />
          <span>PDF·파일</span>
        </button>
        <button type="button" className="way" data-way="paste" id={ids ? 'btnPaste' : undefined} title="복사해 둔 글(문자·메일·메신저)을 붙여넣습니다" disabled={busy} onClick={onPaste}>
          <PasteIcon />
          <span>붙여넣기</span>
        </button>
        <button type="button" className={'way' + (listening ? ' on' : '')} data-way="voice" id={ids ? 'btnVoice' : undefined} title="읽어 주면 받아 적습니다" disabled={busy} aria-pressed={!!listening} onClick={onVoice}>
          <MicIcon />
          <span>{listening ? '듣는 중 · 멈추기' : '말로 입력'}</span>
        </button>
      </div>
      <input ref={photoRef} type="file" accept="image/*" capture="environment" hidden aria-label="서류 사진" onChange={pick('photo')} />
      <input ref={fileRef} type="file" accept=".pdf,.txt,.md,.csv,.html,.htm,application/pdf,text/*,image/*" hidden aria-label="서류 파일" onChange={pick('pdf')} />
    </>
  )
}
