import { useEffect, useRef, useState } from 'react'
import { api, errFull, ApiFail, type DocLang, type DocLevel, type DocSource } from '../api/client'
import { pollJob } from '../api/jobs'
import { ErrorBox } from '../components/Card'
import { ChipsSingle } from '../components/Chip'
import { AddWays } from '../components/AddWays'
import { PrivacyLine } from '../components/DocSheets'
import { BackIcon } from '../components/Icons'
import { LoginSheet } from '../components/LoginSheet'
import { MascotStatus } from '../components/Mascot'
import { OptsFold } from '../components/OptsFold'
import { DOC_TYPES, LANGS, LEVELS, track } from '../lib/docs'
import { nudge } from '../lib/nudge'
import { isOfficeXml, isOldOffice, OLD_OFFICE_MSG, readOfficeFile } from '../lib/readOffice'
import { isTextFile, readTextFile } from '../lib/readText'
import { useDropFile } from '../lib/useDropFile'
import { timing } from '../lib/timing'
import { useVoice } from '../lib/useVoice'
import { readClipboard } from '../lib/clipboard'
import { useStore } from '../store'

const AUTO = { code: '', label: '자동 인식' }

/** 마우스로 쓰는 기기 — 끌어다 놓기를 알려 준다 */
const FINE = typeof window !== 'undefined' && !!window.matchMedia?.('(hover: hover) and (pointer: fine)').matches

/**
 * 서류 넣기 (R1): 넣는 방법 버튼 4개(촬영·사진 / PDF·파일 / 붙여넣기 / 말로 입력) → (필요하면) 읽은 글자를 확인·수정 → 점검하기.
 *  · 문서 화면의 같은 버튼을 누르고 들어왔으면 그 일을 바로 이어서 한다 (store.docIntent)
 *  · 글자가 정확한 파일(글 파일 · 워드 · 한글 · 글자가 든 PDF)은 고르는 즉시 점검까지 간다 — '점검하기'를 한 번 더 누르게 하지 않는다
 *    (유저테스트 2026-11-28, R10). 글자 인식(사진·스캔)이거나 읽으면서 알릴 것이 있으면 확인 단계를 남긴다 — 잘못 읽은 날짜·금액을 고칠 수 있어야 한다
 *  · 내용 없이 '점검하기'를 누르면 무엇이 빠졌는지 알려 주고 넣는 방법을 짚어 준다 — 흐린 버튼을 말없이 죽여 두지 않는다 (ADR-017)
 *  · 사진·PDF는 서버가 글자만 읽고 지운다(POST /docs/extract). 글 파일·워드(.docx)·한글(.hwpx)은 이 기기에서 읽는다(서버로 올리지 않는다)
 *  · 파일을 화면에 끌어다 놓거나 붙여넣어도 된다. [점검하기]는 화면 아래에 붙어 있다 — 글이 길어도 늘 보인다
 *  · 문서 종류(자동 인식)·설명 언어·수준은 기본값이 있으니 한 줄로 접어 둔다
 *  · 글자 인식·음성이 안 되는 환경이면 붙여넣기·타이핑으로 이어 간다 (실패해도 계속)
 */
export function DocNew() {
  const s = useStore()
  const [text, setText] = useState(s.docDraft.text)
  const [source, setSource] = useState<DocSource>(s.docDraft.source)
  const [sample, setSample] = useState<string | null>(s.docDraft.sample)
  const [docType, setDocType] = useState('')
  const [reading, setReading] = useState('')
  const [notes, setNotes] = useState<string[]>([])
  const [error, setError] = useState('')
  const [asked, setAsked] = useState(false) // 내용 없이 점검하기를 눌렀다
  const waysRef = useRef<HTMLDivElement | null>(null)
  const audioRef = useRef<HTMLInputElement | null>(null)
  const areaRef = useRef<HTMLTextAreaElement | null>(null)
  const voice = useVoice(s.docLang, (t) => {
    setText((cur) => (cur ? cur + ' ' : '') + t)
    setSource('voice')
    setSample(null)
  })

  // 팔레트에서 붙여넣은 글은 열리자마자 점검한다
  const auto = useRef(s.docDraft.auto && !!s.docDraft.text.trim())
  useEffect(() => {
    if (!auto.current) return
    auto.current = false
    void s.runAnalyze({ text: s.docDraft.text, source: s.docDraft.source, sample: s.docDraft.sample })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const edit = (v: string) => {
    setText(v)
    if (sample) setSample(null) // 예시를 고치면 더는 예시가 아니다
    if (source === 'sample') setSource('paste')
  }
  /** 글자가 정확하게 읽힌 파일 — 바로 점검한다. note = 결과 화면에 보여 줄 '어떻게 읽었는지' 한 줄 */
  const analyzeNow = (t: string, note: string) => {
    setText(t)
    setSource('pdf')
    setSample(null)
    void s.runAnalyze({ text: t, source: 'pdf', sample: null, docType: docType || null, note })
  }
  const onFile = async (file: File | undefined, kind: DocSource) => {
    if (!file) return
    setError('')
    setNotes([])
    if (isOfficeXml(file)) {
      // 워드·한글(HWPX)은 이 기기에서 풀어 글자만 읽는다 — 글자가 정확하니 바로 점검
      try {
        const r = await readOfficeFile(file)
        const what = r.kind === 'docx' ? '워드' : '한글'
        track('doc_extract', { method: r.kind, pages: 0, ok: true })
        if (r.cut) {
          setText(r.text)
          setSource('pdf')
          setSample(null)
          setNotes([`${what} 파일에서 글자를 읽었어요. 날짜·금액은 원본과 맞춰 보세요.`, '글이 길어 앞에서부터 60,000자까지만 넣었어요. 필요한 쪽만 나눠서 넣으면 더 정확해요.'])
          setTimeout(() => areaRef.current?.focus(), 0)
        } else analyzeNow(r.text, `${what} 파일에서 글자를 읽었어요.`)
      } catch (e) {
        setError(e instanceof Error ? e.message : '파일을 읽지 못했어요')
        track('doc_extract', { ok: false, code: 'OFFICE' })
      }
      return
    }
    if (isOldOffice(file)) {
      setError(OLD_OFFICE_MSG)
      return
    }
    if (isTextFile(file)) {
      // 글 파일은 이 기기에서 읽는다 (UTF-8 · CP949 자동 판별) — 글자가 정확하니 바로 점검
      try {
        const r = await readTextFile(file)
        track('doc_extract', { method: 'text', pages: 0, ok: true })
        if (r.cut) {
          setText(r.text)
          setSource('pdf')
          setSample(null)
          setNotes(['글 파일에서 읽었어요. 날짜·금액이 원본과 같은지 확인해 주세요.', '글이 길어 앞에서부터 60,000자까지만 넣었어요. 필요한 쪽만 나눠서 넣으면 더 정확해요.'])
          setTimeout(() => areaRef.current?.focus(), 0)
        } else analyzeNow(r.text, '글 파일에서 읽었어요.')
      } catch (e) {
        setError(e instanceof Error ? e.message : '파일을 읽지 못했어요')
        track('doc_extract', { ok: false, code: 'TEXT' })
      }
      return
    }
    const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name)
    setReading(kind === 'pdf' && isPdf ? 'PDF에서 글자를 읽는 중…' : '사진에서 글자를 읽는 중…')
    try {
      const r = await api.docExtract(file)
      track('doc_extract', { method: r.method, pages: r.pages, ok: true })
      const warnings = r.warnings ?? []
      // 글자가 든 PDF 는 글자를 그대로 읽었다 — 알릴 것이 없으면 바로 점검
      if (r.method === 'pdf_text' && r.pages > 0 && !warnings.length) {
        analyzeNow(r.text, `PDF에 든 글자를 그대로 읽었어요(${r.pages}쪽).`)
        return
      }
      setText(r.text)
      setSource(isPdf ? 'pdf' : 'photo')
      setSample(null)
      const tips = [...warnings]
      if (r.method === 'ocr') tips.unshift(`${isPdf ? '스캔한 PDF라 글자 인식으로 읽었어요' : '사진에서 읽은 글자예요'}(인식 신뢰도 ${Math.round(r.confidence * 100)}%). 날짜·금액이 원본과 같은지 확인하고 틀린 곳은 고쳐 주세요.`)
      else if (r.method === 'pdf_text' && r.pages > 0) tips.unshift(`PDF에 든 글자를 그대로 읽었어요(${r.pages}쪽). 표가 많은 서류는 줄 순서가 섞일 수 있으니 날짜·금액을 원본과 맞춰 보세요.`)
      setNotes(tips)
      setTimeout(() => areaRef.current?.focus(), 0)
    } catch (e) {
      if (e instanceof ApiFail && e.code === 'TRIAL_EXHAUSTED') useStore.setState({ loginSheet: e.error.message })
      else setError(errFull(e))
      track('doc_extract', { ok: false, code: e instanceof ApiFail ? e.code : 'ERR' })
    } finally {
      setReading('')
    }
  }
  const PASTE_HINT = '‘서류 내용’ 칸에 직접 붙여넣어 주세요'
  const fill = (clip: Promise<string>) => {
    areaRef.current?.focus()
    void clip.then((t) => {
      if (t.trim()) {
        edit(t)
        setSource('paste')
      } else s.showToast(PASTE_HINT)
    })
  }
  const paste = () => fill(readClipboard())
  const toggleVoice = () => {
    if (voice.listening) {
      voice.stop()
      return
    }
    const reason = voice.start()
    if (reason) {
      setError(reason + ' · 녹음 파일을 올려 받아 적을 수도 있어요.')
      audioRef.current?.click()
    }
  }
  // 음성 인식이 안 되는 환경: 녹음 파일 → 서버 전사 (회원만, 전사문은 한 번 건넨 뒤 서버에서 지운다)
  const onAudio = async (file: File | undefined) => {
    if (!file) return
    if (!s.tokens) {
      s.showToast('녹음 파일 받아 적기는 로그인 후 쓸 수 있어요')
      return
    }
    setError('')
    setReading('녹음을 받아 적는 중…')
    try {
      const { job_id } = await api.sttUpload(file, s.docLang)
      const job = await pollJob(job_id, { intervalMs: timing.sttPollMs, timeoutMs: timing.jobTimeoutMs })
      const t = String((job.result as { text?: string } | null)?.text ?? '').trim()
      if (t) {
        setText((cur) => (cur ? cur + ' ' : '') + t)
        setSource('voice')
        setSample(null)
      } else setError('받아 적은 내용이 없어요. 다시 녹음해 주세요')
    } catch (e) {
      setError(errFull(e))
    } finally {
      setReading('')
    }
  }
  const submit = () => {
    setError('')
    if (!text.trim()) {
      // 내용이 없는데 누르면: 무엇이 빠졌는지 알려 주고 넣는 방법을 짚어 준다
      setAsked(true)
      nudge(waysRef.current)
      areaRef.current?.focus()
      return
    }
    void s.runAnalyze({ text, source, sample, docType: docType || null })
  }
  const busy = s.docBusy || !!reading

  // 문서 화면의 '넣는 방법' 버튼을 누르고 들어왔으면 그 일을 바로 이어서 한다.
  // 한 박자 늦춰 한 번만 — 개발 모드(StrictMode)는 effect 를 두 번 돌린다
  const onIntent = useRef<() => void>(() => undefined)
  onIntent.current = () => {
    const intent = useStore.getState().docIntent
    if (!intent) return
    useStore.setState({ docIntent: null })
    if (intent.kind === 'file') void onFile(intent.file, intent.source)
    else if (intent.kind === 'voice') toggleVoice()
    else fill(intent.text)
  }
  useEffect(() => {
    const t = setTimeout(() => onIntent.current(), 0)
    return () => clearTimeout(t)
  }, [])
  const drop = useDropFile((f) => void onFile(f, 'pdf'), !busy)
  return (
    <section
      className={'screen active' + (drop.over ? ' dropping' : '')}
      id="doc-new"
      {...drop.props}
      onPaste={(e) => {
        const f = e.clipboardData.files?.[0]
        if (!f || busy) return
        e.preventDefault()
        void onFile(f, 'pdf')
      }}
    >
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => s.go('docs')}>
            <BackIcon />
          </button>
          <h2>서류 넣기</h2>
        </div>
      </div>
      <div ref={waysRef} id="newWays">
        <AddWays ids busy={busy} listening={voice.listening} onFile={(f, src) => void onFile(f, src)} onPaste={paste} onVoice={toggleVoice} />
        <PrivacyLine />
        {FINE && <p className="small muted drophint">파일을 이 화면에 끌어다 놓아도 돼요.</p>}
      </div>
      <input ref={audioRef} type="file" accept="audio/*" hidden aria-label="녹음 파일" onChange={(e) => (void onAudio(e.target.files?.[0]), (e.target.value = ''))} />
      {(reading || s.docBusy) && (
        <div className="card" style={{ marginTop: 12 }} role="status" id="readingCard">
          <MascotStatus label={reading || '서류를 점검하는 중'} />
          <p className="small muted" style={{ textAlign: 'center' }} id="readingText">
            {reading || '서류를 점검하는 중'}
          </p>
        </div>
      )}
      {notes.map((n) => (
        <p key={n} className="notice" style={{ marginTop: 12 }} role="note">
          {n}
        </p>
      ))}
      <div className="field" style={{ marginTop: 12 }}>
        <label htmlFor="docText" className="label ko">
          서류 내용
        </label>
        <textarea id="docText" ref={areaRef} rows={9} value={text} maxLength={60000} placeholder="서류 내용을 여기에 붙여넣으세요" onChange={(e) => edit(e.target.value)} />
        {text.length > 0 && <div className="small muted">{`${text.length.toLocaleString()}자 · 일부만 넣으면 빠진 내용은 알 수 없어요`}</div>}
      </div>
      {(error || s.docError) && <ErrorBox message={error || s.docError || ''} />}
      <div className="foot stick" style={{ marginTop: 12 }}>
        {asked && !text.trim() && (
          <p className="needmsg" id="analyzeHint" role="alert">
            서류 내용을 먼저 넣어 주세요
          </p>
        )}
        {/* 내용이 없으면 흐리게만 한다 — 눌리고, 누르면 이유를 알려 준다. 일하는 중에만 못 누른다 */}
        <button className="btn primary full" type="button" id="btnAnalyze" disabled={busy} data-ready={String(!busy && !!text.trim())} onClick={submit}>
          {s.docBusy ? '점검하는 중…' : '점검하기'}
        </button>
      </div>
      <div style={{ marginTop: 8 }}>
        <OptsFold
          id="newOptsBtn"
          label="문서 종류 · 설명"
          summary={[[AUTO, ...DOC_TYPES].find((t) => t.code === docType)?.label, LANGS.find((l) => l.code === s.docLang)?.label, LEVELS.find((l) => l.code === s.docLevel)?.label].filter(Boolean).join(' · ')}
        >
          <span className="label ko">문서 종류</span>
          <ChipsSingle name="doc-type" options={[AUTO, ...DOC_TYPES]} value={docType} onChange={setDocType} />
          <span className="label ko">설명 언어</span>
          <ChipsSingle name="doc-lang" nt options={LANGS} value={s.docLang} onChange={(l) => s.setDocPrefs({ lang: l as DocLang })} />
          <span className="label ko">설명 수준</span>
          <ChipsSingle name="doc-level" options={LEVELS} value={s.docLevel} onChange={(l) => s.setDocPrefs({ level: l as DocLevel })} />
        </OptsFold>
      </div>
      <LoginSheet />
    </section>
  )
}
