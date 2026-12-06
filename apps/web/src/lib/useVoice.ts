import { useEffect, useRef, useState } from 'react'
import type { DocLang } from '../api/client'
import { SPEECH_LANG } from './docs'
import { makeRecognizer, voiceSupport, type Recog } from './voice'

/**
 * 말로 입력 (R1 음성 입력·음성 질문): 브라우저 음성 인식(Web Speech)으로 받아 적는다. 설명 언어에 맞춰 인식 언어를 고른다.
 * 지원하지 않거나(HTTPS 아님 등) 실패하면 reason 을 돌려준다 — 화면은 타이핑·녹음 파일로 이어 가게 한다(실패해도 계속).
 */
export function useVoice(lang: DocLang, onText: (finalText: string) => void) {
  const [listening, setListening] = useState(false)
  const rec = useRef<Recog | null>(null)
  const cb = useRef(onText)
  cb.current = onText
  useEffect(() => () => rec.current?.abort(), [])

  const stop = () => {
    rec.current?.stop()
    setListening(false)
  }
  /** 시작. 못 쓰면 이유(문자열), 시작했으면 '' */
  const start = (): string => {
    const sup = voiceSupport()
    if (!sup.ok) return sup.reason
    const r = makeRecognizer()
    if (!r) return '이 브라우저는 음성 입력을 지원하지 않아요. 타이핑으로 입력해 주세요'
    r.lang = SPEECH_LANG[lang] ?? 'ko-KR'
    r.interimResults = false
    r.continuous = true
    r.onresult = (e) => {
      let text = ''
      for (let i = e.resultIndex; i < e.results.length; i++) if (e.results[i].isFinal) text += e.results[i][0].transcript
      if (text.trim()) cb.current(text.trim())
    }
    r.onerror = () => setListening(false)
    r.onend = () => setListening(false)
    rec.current = r
    try {
      r.start()
      setListening(true)
      return ''
    } catch {
      return '마이크를 켤 수 없어요. 타이핑으로 입력해 주세요'
    }
  }
  return { listening, start, stop }
}
