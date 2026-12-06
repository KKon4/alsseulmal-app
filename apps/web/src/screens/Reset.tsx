import { useState } from 'react'
import { api, ApiFail, errMessage } from '../api/client'
import { homeScreen, useStore } from '../store'

/** 비밀번호 재설정 (딥 링크 /reset?token=…): POST /api/auth/password/reset → 바로 로그인 */
export function Reset() {
  const s = useStore()
  const token = s.deepToken
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const can = pw.length >= 8 && pw === pw2 && !busy && !!token
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!can) return
    setBusy(true)
    setErr(null)
    try {
      const r = await api.reset(token, pw)
      s.setAuth(r.tokens, true)
      await s.afterAuth(r.user)
      useStore.setState({ deepToken: '' })
      s.showToast('비밀번호를 바꿨어요')
      s.go(homeScreen(useStore.getState()))
    } catch (e2) {
      setErr(e2 instanceof ApiFail && e2.code === 'INVALID_TOKEN' ? '링크가 만료됐거나 이미 쓰였어요. 비밀번호 찾기를 다시 해 주세요' : errMessage(e2))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="screen active" id="reset">
      <div className="appbar">
        <h2>새 비밀번호</h2>
      </div>
      {!token ? (
        <div className="card" role="alert">
          <p className="ink">재설정 링크가 올바르지 않아요.</p>
          <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => s.go('forgot')}>
            비밀번호 찾기
          </button>
        </div>
      ) : (
        <form className="stack" onSubmit={submit} noValidate>
          <label className="field">
            <span className="label ko">새 비밀번호 (8자 이상)</span>
            <input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
          </label>
          <label className="field">
            <span className="label ko">비밀번호 확인</span>
            <input type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
          </label>
          {pw2 && pw !== pw2 && <p className="small hint-bad">비밀번호가 서로 달라요</p>}
          {err && (
            <p className="small" role="alert" style={{ color: 'var(--danger)', fontWeight: 700 }}>
              {err}
            </p>
          )}
          <button className="btn primary full" type="submit" disabled={!can}>
            {busy ? '바꾸는 중…' : '비밀번호 바꾸기'}
          </button>
        </form>
      )}
    </section>
  )
}
