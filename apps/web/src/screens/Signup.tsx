import { useState } from 'react'
import { api, ApiFail, errMessage } from '../api/client'
import { BackIcon } from '../components/Icons'
import { Sheet } from '../components/Sheet'
import { openDevLink } from '../lib/devLink'
import { useStore } from '../store'

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/** 회원가입 (덱): 이메일 · 비밀번호(8자 이상) · 확인 · 약관(전체/필수 2/선택 1) → 인증 메일 → 가입 완료 팝업 */
export function Signup() {
  const s = useStore()
  const [email, setEmail] = useState('')
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [terms, setTerms] = useState(false)
  const [privacy, setPrivacy] = useState(false)
  const [marketing, setMarketing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState<{ devLink: string | null } | null>(null)
  const all = terms && privacy && marketing
  const emailOk = EMAIL_RE.test(email.trim())
  const pwOk = pw.length >= 8
  const same = pw === pw2
  const can = emailOk && pwOk && same && terms && privacy && !busy

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    if (!can) {
      // 아직 가입할 수 없으면: 아무 일도 없는 것처럼 두지 않고 무엇이 빠졌는지 알려 준다 (리뷰 반영 2026-11-26)
      setErr(!emailOk ? '이메일을 확인해 주세요' : !pwOk ? '비밀번호를 8자 이상으로 정해 주세요' : !same ? '비밀번호가 서로 달라요' : '필수 약관에 동의해 주세요')
      return
    }
    setBusy(true)
    setErr(null)
    try {
      const r = await api.signup({ email: email.trim(), password: pw, agree_terms: terms && privacy, agree_marketing: marketing })
      s.setAuth(r.tokens, true)
      await s.afterAuth(r.user, { isNew: true })
      setDone({ devLink: r.dev_link ?? null })
    } catch (e2) {
      setErr(e2 instanceof ApiFail && e2.code === 'EMAIL_TAKEN' ? '이미 가입한 이메일이에요. 로그인해 주세요' : errMessage(e2))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="screen active" id="signup">
      <div className="appbar">
        <div className="row" style={{ gap: 2 }}>
          <button className="iconbtn back" type="button" aria-label="뒤로" onClick={() => s.go('login')}>
            <BackIcon />
          </button>
          <h2>회원가입</h2>
        </div>
      </div>
      <form className="stack" onSubmit={submit} noValidate>
        <label className="field">
          <span className="label ko">이메일</span>
          <input type="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={!!email && !emailOk} />
        </label>
        {email && !emailOk && <p className="small hint-bad">이메일 형식을 확인해 주세요</p>}
        <label className="field">
          <span className="label ko">비밀번호 (8자 이상)</span>
          <input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} aria-invalid={!!pw && !pwOk} />
        </label>
        {pw && !pwOk && <p className="small hint-bad">8자 이상으로 정해 주세요</p>}
        <label className="field">
          <span className="label ko">비밀번호 확인</span>
          <input type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} aria-invalid={!!pw2 && !same} />
        </label>
        {pw2 && !same && <p className="small hint-bad">비밀번호가 서로 달라요</p>}
        <div className="card checks">
          <label className="check strong">
            <input
              type="checkbox"
              checked={all}
              onChange={(e) => {
                const v = e.target.checked
                setTerms(v)
                setPrivacy(v)
                setMarketing(v)
              }}
            />
            <span>전체 동의</span>
          </label>
          <div className="divider"></div>
          <label className="check">
            <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} />
            <span>
              서비스 이용약관 <b className="req">[필수]</b>
            </span>
          </label>
          <label className="check">
            <input type="checkbox" checked={privacy} onChange={(e) => setPrivacy(e.target.checked)} />
            <span>
              개인정보 수집·이용 <b className="req">[필수]</b>
            </span>
          </label>
          <label className="check">
            <input type="checkbox" checked={marketing} onChange={(e) => setMarketing(e.target.checked)} />
            <span>
              마케팅 수신 <span className="muted">[선택]</span>
            </span>
          </label>
        </div>
        {err && (
          <p className="small" role="alert" style={{ color: 'var(--danger)', fontWeight: 700 }}>
            {err}
          </p>
        )}
        <button className="btn primary full" type="submit" id="btnSignup" disabled={busy} data-ready={String(can)}>
          {busy ? '보내는 중…' : '인증 메일 보내기'}
        </button>
      </form>
      {done && (
        <Sheet title="가입 완료" center id="signupDone">
          <p className="ink">알쓸말에 오신 것을 환영해요. 이제 받은 서류를 넣어 볼까요?</p>
          <p className="small muted" style={{ marginTop: 6 }}>
            점검한 서류의 결과와 기한 카드가 저장되고, 기한이 다가오면 알려 드려요.
          </p>
          {done.devLink && (
            <p style={{ marginTop: 10 }}>
              <a className="linkbtn" href={done.devLink} onClick={(e) => openDevLink(done.devLink!, e)} id="devLink">
                (개발용) 인증 링크 열기
              </a>
            </p>
          )}
          <button className="btn primary full" type="button" id="btnSignupStart" style={{ marginTop: 14 }} onClick={() => {
              // 새로 가입했으면 내 정보·설정이 아니라 서류 넣기부터 (기한 저장처럼 목적이 있던 경우는 그대로)
              if (s.afterLogin === 'mypage' || s.afterLogin === 'settings') useStore.setState({ afterLogin: null })
              s.finishLogin()
            }}
          >
            시작하기
          </button>
        </Sheet>
      )}
    </section>
  )
}
