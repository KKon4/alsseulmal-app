// Web Speech API (Chrome·Edge·Safari). 타입은 lib.dom에 없어 최소 정의
export type Recog = {
  lang: string
  interimResults: boolean
  continuous: boolean
  start: () => void
  stop: () => void
  abort: () => void
  onresult: ((e: { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
}
export function voiceSupport(): { ok: boolean; reason: string } {
  const w = window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }
  if (!w.SpeechRecognition && !w.webkitSpeechRecognition)
    return { ok: false, reason: '이 브라우저는 음성 입력을 지원하지 않아요. 타이핑으로 입력해 주세요' }
  if (!window.isSecureContext)
    return { ok: false, reason: '마이크는 HTTPS 또는 localhost 주소에서만 쓸 수 있어요. 타이핑으로 입력해 주세요' }
  return { ok: true, reason: '' }
}

export function makeRecognizer(): Recog | null {
  const w = window as unknown as { SpeechRecognition?: new () => Recog; webkitSpeechRecognition?: new () => Recog }
  const C = w.SpeechRecognition ?? w.webkitSpeechRecognition
  return C ? new C() : null
}
