import { useState } from 'react'
import { api, ApiFail, errMessage, oauthRedirect, type OAuthProvider } from '../api/client'
import { nav } from '../lib/nav'
import { saveOAuthReturn, saveOAuthState } from '../lib/oauthReturn'
import { homeScreen, useStore } from '../store'

const NOT_READY = '아직 준비 중이에요. 이메일로 로그인해 주세요'

/** 로그인 (덱): 이메일 · 비밀번호 · 자동 로그인 · 비밀번호 찾기 · 카카오/Google · 회원가입 · 로그인 없이 둘러보기 */
export function Login() {
  const s = useStore()
  const [email, setEmail] = useState('')
  const [pw, setPw] = useState('')
  const [remember, setRemember] = useState(true)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!email.trim() || !pw) {
      setErr('이메일과 비밀번호를 입력해 주세요')
      return
    }
    setBusy(true)
    setErr(null)
    try {
      const r = await api.login({ email: email.trim(), password: pw })
      s.setAuth(r.tokens, remember)
      await s.afterAuth(r.user)
      s.showToast(`${r.user.nickname}님, 반가워요`)
      s.finishLogin()
    } catch (e2) {
      setErr(e2 instanceof ApiFail && e2.code === 'INVALID_CREDENTIALS' ? '이메일 또는 비밀번호가 맞지 않아요' : errMessage(e2))
    } finally {
      setBusy(false)
    }
  }
  // 소셜 로그인: 인가 URL을 받아 공급사로 이동 → /oauth/{p}?code&state 로 돌아온다 (OAuthCallback 화면)
  const oauth = async (p: OAuthProvider) => {
    setErr(null)
    setBusy(true)
    try {
      const { url } = await api.oauthUrl(p, oauthRedirect(p))
      // 콜백에서 대조할 state를 떠나기 전에 보관 (없으면 이동하지 않는다)
      const state = new URL(url).searchParams.get('state')
      if (!state) throw new ApiFail(0, { code: 'OAUTH_FAILED', message: '로그인 요청을 만들지 못했어요. 다시 시도해 주세요' })
      saveOAuthState(p, state)
      saveOAuthReturn({ afterLogin: s.afterLogin, pendingSave: s.pendingSave, remember })
      nav.assign(url)
    } catch (e2) {
      if (e2 instanceof ApiFail && (e2.code === 'OAUTH_DISABLED' || e2.status === 501)) setErr(NOT_READY)
      else setErr(errMessage(e2))
      setBusy(false)
    }
  }

  return (
    <section className="screen active" id="login">
      <div className="authhead">
        <div className="mark" data-nt="">
          알쓸<b>말</b>
        </div>
        <p className="small muted">받은 서류, 위험과 기한까지 읽기</p>
      </div>
      {s.loginNotice && (
        <p className="notice" role="note" id="loginNotice">
          {s.loginNotice}
        </p>
      )}
      <form className="stack" onSubmit={submit} noValidate>
        <label className="field">
          <span className="label ko">이메일</span>
          <input type="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">
          <span className="label ko">비밀번호</span>
          <input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} />
        </label>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <label className="check">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            <span>자동 로그인</span>
          </label>
          <button className="linkbtn" type="button" onClick={() => s.go('forgot')}>
            비밀번호 찾기
          </button>
        </div>
        {err && (
          <p className="small" role="alert" style={{ color: 'var(--danger)', fontWeight: 700 }}>
            {err}
          </p>
        )}
        <button className="btn primary full" type="submit" id="btnLogin" disabled={busy}>
          {busy ? '로그인 중…' : '로그인'}
        </button>
      </form>
      <div className="stack" style={{ marginTop: 12 }}>
        <button className="btn full kakao" type="button" disabled={busy} onClick={() => oauth('kakao')}>
          카카오로 계속하기
        </button>
        <button className="btn full" type="button" disabled={busy} onClick={() => oauth('google')}>
          Google로 계속하기
        </button>
      </div>
      <div className="row" style={{ justifyContent: 'center', marginTop: 12, gap: 4 }}>
        <button className="linkbtn" type="button" onClick={() => s.go('signup')}>
          회원가입
        </button>
        <span className="muted" aria-hidden="true">
          ·
        </span>
        <button
          className="linkbtn"
          type="button"
          id="btnBrowse"
          onClick={() => {
            useStore.setState({ loginNotice: null, afterLogin: null })
            s.go(homeScreen(s))
          }}
        >
          로그인 없이 둘러보기
        </button>
      </div>
    </section>
  )
}
