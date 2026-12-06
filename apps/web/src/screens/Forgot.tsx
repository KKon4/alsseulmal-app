import { useState } from 'react'
import { api, errMessage } from '../api/client'
import { BackIcon } from '../components/Icons'
import { openDevLink } from '../lib/devLink'
import { useStore } from '../store'

/** 비밀번호 찾기: POST /api/auth/password/forgot → 재설정 메일 (가입 여부는 알려 주지 않음) */
export function Forgot() {
  const go = useStore((s) => s.go)
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState<{ devLink: string | null } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!email.trim()) {
      setErr('이메일을 입력해 주세요')
      return
    }
    setBusy(true)
    setErr(null)
    try {
      const r = await api.forgot(email.trim())
      setSent({ devLink: r.dev_link ?? null })
    } catch (e2) {
      setErr(errMessage(e2))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="screen active" id="forgot">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => go('login')}>
            <BackIcon />
          </button>
          <h2>비밀번호 찾기</h2>
        </div>
      </div>
      {sent ? (
        <div className="card pop" role="status">
          <p className="ink" style={{ fontWeight: 700 }}>
            가입한 이메일이라면 재설정 메일을 보냈어요.
          </p>
          <p className="small muted" style={{ marginTop: 6 }}>
            메일의 링크를 눌러 새 비밀번호를 정해 주세요.
          </p>
          {sent.devLink && (
            <p style={{ marginTop: 10 }}>
              <a className="linkbtn" href={sent.devLink} onClick={(e) => openDevLink(sent.devLink!, e)}>
                (개발용) 재설정 링크 열기
              </a>
            </p>
          )}
          <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => go('login')}>
            로그인으로
          </button>
        </div>
      ) : (
        <form className="stack" onSubmit={submit} noValidate>
          <p className="small muted">가입한 이메일을 적으면 비밀번호 재설정 링크를 보내 드려요.</p>
          <label className="field">
            <span className="label ko">이메일</span>
            <input type="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          {err && (
            <p className="small" role="alert" style={{ color: 'var(--danger)', fontWeight: 700 }}>
              {err}
            </p>
          )}
          <button className="btn primary full" type="submit" disabled={busy}>
            {busy ? '보내는 중…' : '재설정 메일 보내기'}
          </button>
        </form>
      )}
    </section>
  )
}
