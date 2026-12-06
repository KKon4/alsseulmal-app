import { useEffect, useState } from 'react'
import { api, ApiFail, errMessage } from '../api/client'
import { LoadingDots } from '../components/Card'
import { openDevLink } from '../lib/devLink'
import { qk, queryClient } from '../queryClient'
import { homeScreen, useStore } from '../store'

// StrictMode에서 effect가 두 번 돌아도 같은 토큰은 한 번만 보낸다
const inflight = new Map<string, Promise<unknown>>()
function verifyOnce(token: string) {
  let p = inflight.get(token)
  if (!p) {
    p = api.verify(token)
    inflight.set(token, p)
  }
  return p as ReturnType<typeof api.verify>
}

/** 이메일 인증 (딥 링크 /verify?token=…): POST /api/auth/verify */
export function Verify() {
  const s = useStore()
  const token = s.deepToken
  const [state, setState] = useState<'loading' | 'ok' | 'fail'>(token ? 'loading' : 'fail')
  const [msg, setMsg] = useState('')
  const [resent, setResent] = useState<string | null>(null)
  useEffect(() => {
    if (!token) return
    let alive = true
    verifyOnce(token)
      .then((user) => {
        if (!alive) return
        if (useStore.getState().tokens) queryClient.setQueryData(qk.me, user)
        setState('ok')
      })
      .catch((e) => {
        if (!alive) return
        setState('fail')
        setMsg(e instanceof ApiFail && e.code === 'INVALID_TOKEN' ? '링크가 만료됐거나 이미 쓰였어요.' : errMessage(e))
      })
    return () => {
      alive = false
    }
  }, [token])
  const resend = async () => {
    try {
      const r = await api.resendVerify()
      setResent(r.dev_link ?? '')
      s.showToast('인증 메일을 다시 보냈어요')
    } catch (e) {
      s.showToast(errMessage(e))
    }
  }
  return (
    <section className="screen active" id="verify">
      <div className="appbar">
        <h2>이메일 인증</h2>
      </div>
      {state === 'loading' && <LoadingDots label="인증 확인 중" />}
      {state === 'ok' && (
        <div className="card pop" role="status">
          <p className="ink" style={{ fontWeight: 900, fontSize: 18 }}>
            이메일 인증이 끝났어요
          </p>
          <p className="small muted" style={{ marginTop: 6 }}>
            이제 서류와 기한 카드를 저장할 수 있어요.
          </p>
          <button
            className="btn primary full"
            type="button"
            style={{ marginTop: 12 }}
            onClick={() => {
              useStore.setState({ deepToken: '' })
              s.go(s.tokens ? homeScreen(s) : 'login')
            }}
          >
            {s.tokens ? '시작하기' : '로그인하기'}
          </button>
        </div>
      )}
      {state === 'fail' && (
        <div className="card" role="alert">
          <p className="ink" style={{ fontWeight: 700 }}>
            {msg || '인증 링크가 올바르지 않아요.'}
          </p>
          {s.tokens ? (
            <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={resend}>
              인증 메일 다시 보내기
            </button>
          ) : (
            <button className="btn full" type="button" style={{ marginTop: 12 }} onClick={() => s.go('login')}>
              로그인하기
            </button>
          )}
          {resent && (
            <p style={{ marginTop: 10 }}>
              <a className="linkbtn" href={resent} onClick={(e) => openDevLink(resent, e)}>
                (개발용) 인증 링크 열기
              </a>
            </p>
          )}
        </div>
      )}
    </section>
  )
}
