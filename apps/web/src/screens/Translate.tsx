import { useEffect, useRef, useState } from 'react'
import { api, ApiFail } from '../api/client'
import { pollJob } from '../api/jobs'
import { AppbarActions } from '../components/AppbarActions'
import { ErrorBox, LoadingDots } from '../components/Card'
import { LoginSheet } from '../components/LoginSheet'
import { ResultCard } from '../components/ResultCard'
import { joinLabels, labelOf, shortLabel, youShort } from '../lib/labels'
import { timing } from '../lib/timing'
import { makeRecognizer, voiceSupport, type Recog } from '../lib/voice'
import { SAMPLE_TEXT, useStore, type ChipKind, type Mode } from '../store'

// 녹음 파일 제한 (명세 5장: 20MB, 10분, m4a/mp3/wav/webm) — 업로드 전에 클라이언트에서도 검사
const MAX_BYTES = 20 * 1024 * 1024
const MAX_SEC = 600
const AUDIO_EXT = /\.(m4a|mp3|wav|webm)$/i

/** 오디오 길이(초). 브라우저가 못 읽으면 null (서버가 다시 검사) */
function audioDuration(f: File): Promise<number | null> {
  return new Promise((resolve) => {
    try {
      if (typeof URL.createObjectURL !== 'function') return resolve(null)
      const url = URL.createObjectURL(f)
      const a = new Audio()
      const done = (v: number | null) => {
        URL.revokeObjectURL(url)
        resolve(v)
      }
      const t = setTimeout(() => done(null), 3000)
      a.preload = 'metadata'
      a.onloadedmetadata = () => {
        clearTimeout(t)
        done(Number.isFinite(a.duration) ? a.duration : null)
      }
      a.onerror = () => {
        clearTimeout(t)
        done(null)
      }
      a.src = url
    } catch {
      resolve(null)
    }
  })
}

const MODES: { mode: Mode; label: string }[] = [
  { mode: 'voice', label: '🎤 음성' },
  { mode: 'file', label: '📁 녹음' },
  { mode: 'type', label: '⌨ 타이핑' },
]

// 번역에 같이 보내는 상황 칩 (해설 화면의 칩과 같은 프리셋)
const TR_CHIP_LABEL: Record<ChipKind, string> = { relation: '관계', situation: '상황', mood: '분위기' }

const WAVE = Array.from({ length: 18 })

export function Translate() {
  const s = useStore()
  const { groups, me, you, text, setText, inputMode, setInputMode, result, resultNotice, translating, translateError } = s
  const [voiceStatus, setVoiceStatus] = useState('')
  const [listening, setListening] = useState(false)
  const [interim, setInterim] = useState('')
  const [slow, setSlow] = useState(false)
  const voice = voiceSupport()
  const [file, setFile] = useState<{ name: string; size: number } | null>(null)
  const [fileProg, setFileProg] = useState(0)
  const [fileStatus, setFileStatus] = useState('')
  const recogRef = useRef<Recog | null>(null)
  const resultRef = useRef<HTMLDivElement | null>(null)
  const fileInput = useRef<HTMLInputElement | null>(null)

  const meLabel = shortLabel(labelOf(groups, me.gen))
  const youLabel = youShort(groups, you)

  useEffect(() => () => recogRef.current?.abort(), [])
  useEffect(() => {
    setSlow(false)
    if (!translating) return
    const t = setTimeout(() => setSlow(true), 5000)
    return () => clearTimeout(t)
  }, [translating])
  const hasResult = !!result
  useEffect(() => {
    if (hasResult && resultRef.current) {
      const sc = resultRef.current.closest('.screen')
      setTimeout(() => sc?.scrollTo({ top: Math.max(0, (resultRef.current?.offsetTop ?? 0) - 12), behavior: 'smooth' }), 200)
    }
  }, [hasResult])
  useEffect(() => {
    if (hasResult) s.setCaption('③ 뜻풀이가 아니라 상대의 말로')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasResult])

  // ---------- 음성 (실시간, 기기 STT) ----------
  const startVoice = () => {
    recogRef.current?.abort()
    if (s.autoplay) {
      // 데모 자동 재생: 마이크는 자동화할 수 없어 전사 결과를 흉내 낸다 (화면 흐름은 실제와 같음)
      setText('')
      setListening(true)
      setVoiceStatus('듣는 중… (데모)')
      setTimeout(() => {
        setListening(false)
        setVoiceStatus('인식 완료')
        let i = 0
        const id = setInterval(() => {
          i++
          setText(SAMPLE_TEXT.slice(0, i))
          if (i >= SAMPLE_TEXT.length) clearInterval(id)
        }, 2000 / SAMPLE_TEXT.length)
      }, 2500)
      return
    }
    if (!voice.ok) {
      setVoiceStatus(voice.reason)
      return
    }
    const r = makeRecognizer()
    if (!r) {
      setVoiceStatus(voice.reason || '이 브라우저는 음성 입력을 지원하지 않아요. 타이핑으로 입력해 주세요')
      return
    }
    r.lang = 'ko-KR'
    r.interimResults = true
    r.continuous = false
    let finalText = ''
    r.onresult = (e) => {
      let mid = ''
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i]
        if (res.isFinal) finalText += res[0].transcript
        else mid += res[0].transcript
      }
      setInterim(mid.trim())
      if (finalText.trim()) setText(finalText.trim())
    }
    r.onerror = (e) => {
      setListening(false)
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        setVoiceStatus(
          window.isSecureContext
            ? '마이크 권한이 거부됐어요. 타이핑으로 입력해 주세요'
            : '마이크는 HTTPS 또는 localhost 주소에서만 쓸 수 있어요. 타이핑으로 입력해 주세요',
        )
      } else if (e.error === 'no-speech') setVoiceStatus('말소리가 들리지 않았어요. 다시 눌러 말해 주세요')
      else setVoiceStatus('음성 인식이 중단됐어요. 타이핑으로 입력해 주세요')
    }
    r.onend = () => {
      setListening(false)
      setInterim('')
      setVoiceStatus((v) => (v.startsWith('듣는 중') ? (finalText ? '인식 완료' : '다시 눌러 말해 주세요') : v))
    }
    setText('')
    setVoiceStatus('듣는 중…')
    setListening(true)
    recogRef.current = r
    try {
      r.start()
    } catch {
      setListening(false)
      setVoiceStatus('음성 인식을 시작할 수 없어요. 타이핑으로 입력해 주세요')
    }
  }

  // ---------- 녹음 파일 (서버 전사: 업로드 → job 폴링 3초) ----------
  const onFile = async (f: File) => {
    if (!s.tokens) {
      s.requireLogin('translate')
      return
    }
    setFile({ name: f.name, size: f.size })
    setText('')
    if (!AUDIO_EXT.test(f.name) && !f.type.startsWith('audio/')) {
      setFileProg(0)
      setFileStatus('m4a·mp3·wav·webm 파일만 올릴 수 있어요')
      return
    }
    if (f.size > MAX_BYTES) {
      setFileProg(0)
      setFileStatus('20MB 이하 파일만 올릴 수 있어요')
      return
    }
    const sec = await audioDuration(f)
    if (sec !== null && sec > MAX_SEC) {
      setFileProg(0)
      setFileStatus('10분 이내 녹음만 전사할 수 있어요')
      return
    }
    setFileProg(10)
    setFileStatus('업로드 중…')
    const tick = setInterval(() => setFileProg((p) => Math.min(90, p + 3)), 600)
    try {
      const ref = await api.sttUpload(f)
      setFileStatus('전사 중… (끝나면 알림으로도 알려 드려요)')
      const job = await pollJob(ref.job_id, { intervalMs: timing.sttPollMs, timeoutMs: timing.jobTimeoutMs })
      setFileProg(100)
      const t = typeof job.result?.text === 'string' ? job.result.text : ''
      setFileStatus(t ? `전사 완료: ‘${t}’` : '전사 결과가 비었어요')
      setText(t.slice(0, 200))
    } catch (e) {
      setFileProg(0)
      if (e instanceof ApiFail && e.code === 'STT_UNSUPPORTED') setFileStatus('이 서버는 녹음 전사를 지원하지 않아요. 타이핑으로 입력해 주세요')
      else setFileStatus(e instanceof ApiFail ? `${e.error.message}${e.error.hint ? ' · ' + e.error.hint : ''}` : '전사에 실패했어요')
    } finally {
      clearInterval(tick)
    }
  }

  const setMode = (m: Mode) => {
    if (m !== 'voice') recogRef.current?.abort()
    setInputMode(m)
    s.clearResult()
    if (m === 'voice') startVoice()
    if (m === 'type' && !text) setText(SAMPLE_TEXT)
    if (m === 'file') {
      setFileStatus(file ? fileStatus : '')
    }
  }

  const placeholder =
    inputMode === 'voice' ? '말씀하세요' : inputMode === 'file' ? '녹음 파일을 전사하는 중…' : '상대의 말, 또는 내 말을 입력하세요'

  return (
    <section className="screen active" id="translate">
      <div className="appbar">
        <button className="pair" type="button" aria-label="집단 바꾸기" onClick={() => s.go('onboarding-2')}>
          <span className="me">{meLabel} (나)</span>
          <span className="arrow">→</span>
          <span className="you">{youLabel}</span>
        </button>
        <AppbarActions />
      </div>

      <div className="card">
        <span className="label ko">내 말 ({joinLabels(groups, [me.gen, ...me.orgs])})</span>
        <textarea
          id="srcText"
          rows={3}
          style={{ marginTop: 8 }}
          aria-label="번역할 문장"
          placeholder={placeholder}
          maxLength={200}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="row" style={{ justifyContent: 'flex-end', marginTop: 2 }}>
          <span className="small muted" aria-live="off">
            {text.length}/200
          </span>
        </div>
        <div className="modes" id="modes" role="tablist" aria-label="입력 방식">
          {MODES.map((m) => (
            <button
              key={m.mode}
              type="button"
              data-mode={m.mode}
              role="tab"
              aria-selected={inputMode === m.mode}
              className={inputMode === m.mode ? 'on' : ''}
              disabled={m.mode === 'voice' && !voice.ok && !s.autoplay}
              title={m.mode === 'voice' && !voice.ok ? voice.reason : undefined}
              onClick={() => setMode(m.mode)}
            >
              {m.label}
            </button>
          ))}
        </div>
        <div className="row" style={{ marginTop: 10, gap: 6 }} aria-label="상황 (선택)">
          <span className="small muted" style={{ marginRight: 2 }}>
            상황
          </span>
          {(Object.keys(TR_CHIP_LABEL) as ChipKind[]).map((k) => (
            <button
              key={k}
              className={'chip' + (s.trChips[k] ? ' on' : '')}
              type="button"
              data-trchip={k}
              aria-label={`${TR_CHIP_LABEL[k]}: ${s.trChips[k] ?? '미지정'} (탭하면 바꿔요)`}
              onClick={() => s.cycleTrChip(k)}
            >
              {TR_CHIP_LABEL[k]}: {s.trChips[k] ?? '미지정'}
            </button>
          ))}
        </div>
        {!voice.ok && !s.autoplay && inputMode !== 'voice' && (
          <p className="small muted" id="voiceUnavailable" style={{ marginTop: 6 }}>
            🎤 {voice.reason}
          </p>
        )}
        {inputMode === 'voice' && (
          <div id="voicePanel">
            {listening && (
              <div className="wave" aria-hidden="true">
                {WAVE.map((_, i) => (
                  <i key={i}></i>
                ))}
              </div>
            )}
            <p className="small muted" style={{ textAlign: 'center', marginTop: listening ? 0 : 10 }} id="voiceStatus" role="status">
              {interim ? `“${interim}”` : voiceStatus || '‘🎤 음성’을 누르면 듣기 시작해요'}
            </p>
          </div>
        )}
        {inputMode === 'file' && (
          <div id="filePanel">
            <input
              ref={fileInput}
              type="file"
              accept="audio/*,.m4a,.mp3,.wav,.webm"
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) onFile(f)
                e.target.value = ''
              }}
            />
            <button className="filerow" type="button" style={{ width: '100%', textAlign: 'left' }} onClick={() => fileInput.current?.click()}>
              <div className="ico">{file ? (file.name.split('.').pop() ?? 'm4a').slice(0, 4) : '＋'}</div>
              <div className="meta">
                <div className="name">{file ? file.name : '녹음 파일 고르기 (m4a·mp3·wav·webm, 10분 이내)'}</div>
                <div className="progress">
                  <i id="fileProg" style={{ width: fileProg + '%' }}></i>
                </div>
              </div>
            </button>
            <p className="small muted" id="fileStatus" style={{ marginTop: 8 }} role="status">
              {fileStatus || '파일을 고르면 서버에서 전사해 입력창에 채워요'}
            </p>
          </div>
        )}
        <button
          className="btn primary full"
          type="button"
          id="btnTranslate"
          style={{ marginTop: 12 }}
          disabled={translating || listening}
          onClick={() => {
            recogRef.current?.abort()
            s.runTranslate()
          }}
        >
          번역하기
        </button>
      </div>

      {translating && !result?.phrase && <LoadingDots label="번역 중" style={{ marginTop: 12 }} />}
      {translating && slow && !result?.phrase && (
        <p className="small muted" style={{ textAlign: 'center' }} role="status">
          AI가 상대 집단의 말을 고르는 중이에요… 서버에 따라 최대 1분 걸릴 수 있어요
        </p>
      )}
      {translateError && <ErrorBox message={translateError} onRetry={() => s.runTranslate()} />}
      {result && (
        <div ref={resultRef}>
          <ResultCard
            result={result}
            notice={resultNotice}
            targetLabel={youLabel}
            saving={s.saving}
            onContext={() => s.openContext(text.trim() || undefined, result.id)}
            onSave={() => s.saveResult()}
            onAsk={() => {
              s.setAskDraft(`'${(result.sources[0]?.term ?? text.trim()).slice(0, 30)}'가 무슨 뜻이에요?`)
              if (s.tokens) s.go('community-ask')
              else s.requireLogin('community-ask')
            }}
          />
        </div>
      )}
      <LoginSheet />
    </section>
  )
}
