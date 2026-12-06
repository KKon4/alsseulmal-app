import { useEffect, useState } from 'react'
import { api, ApiFail, errMessage, oauthRedirect, type AuthOut } from '../api/client'
import { LoadingDots } from '../components/Card'
import { takeOAuthReturn, takeOAuthState } from '../lib/oauthReturn'
import { homeScreen, useStore } from '../store'

const NAME = { kakao: '카카오', google: 'Google' } as const

// StrictMode에서 effect가 두 번 돌아도 같은 code는 한 번만 교환한다 (code·state는 일회용)
const inflight = new Map<string, Promise<AuthOut>>()

/** 소셜 로그인 콜백 (/oauth/{kakao|google}?code&state): POST /api/auth/oauth/{p} → 이메일 로그인과 같은 후처리 */
export function OAuthCallback() {
  const s = useStore()
  const deep = s.deepOAuth
  const [err, setErr] = useState<{ msg: string; hint?: string | null } | null>(null)

  useEffect(() => {
    if (!deep) return
    let p = deep.code ? inflight.get(deep.code) : undefined
    if (!p) {
      // 보관한 state는 결과와 상관없이 한 번 쓰고 지운다
      const saved = takeOAuthState(deep.provider)
      if (deep.error || !deep.code || !deep.state) {
        takeOAuthReturn()
        setErr({ msg: deep.error === 'access_denied' ? '로그인을 취소했어요' : '로그인 정보를 받지 못했어요. 다시 시도해 주세요' })
        return
      }
      // 로그인 CSRF 방지: 이 브라우저가 시작한 요청이 아니면 API를 부르지 않는다
      if (!saved || saved !== deep.state) {
        takeOAuthReturn()
        setErr({ msg: '로그인 요청이 일치하지 않아요. 다시 시도해 주세요' })
        return
      }
      p = api.oauthLogin(deep.provider, { code: deep.code, state: deep.state, redirect_uri: oauthRedirect(deep.provider) })
      inflight.set(deep.code, p)
    }
    let alive = true
    p.then(async (r) => {
      if (!alive) return
      const back = takeOAuthReturn()
      const st = useStore.getState()
      useStore.setState({ deepOAuth: null, afterLogin: back?.afterLogin ?? st.afterLogin, pendingSave: back?.pendingSave ?? st.pendingSave })
      st.setAuth(r.tokens, back?.remember ?? true)
      await st.afterAuth(r.user)
      st.showToast(`${r.user.nickname}님, 반가워요`)
      useStore.getState().finishLogin()
    }).catch((e) => {
      if (!alive) return
      takeOAuthReturn()
      if (e instanceof ApiFail && e.code === 'INVALID_TOKEN') setErr({ msg: '로그인 요청이 만료됐어요. 다시 시도해 주세요' })
      else if (e instanceof ApiFail && (e.code === 'OAUTH_DISABLED' || e.status === 501)) setErr({ msg: '아직 준비 중이에요. 이메일로 로그인해 주세요' })
      else setErr({ msg: errMessage(e), hint: e instanceof ApiFail ? e.error.hint : null })
    })
    return () => {
      alive = false
    }
  }, [deep])

  return (
    <section className="screen active" id="oauth">
      <div className="authhead">
        <div className="mark" data-nt="">
          알쓸<b>말</b>
        </div>
      </div>
      {!err ? (
        <div className="card" role="status">
          <p className="ink" style={{ fontWeight: 700, textAlign: 'center' }}>
            {deep ? `${NAME[deep.provider]} 계정으로 로그인하는 중…` : '로그인 정보가 없어요'}
          </p>
          {deep && <LoadingDots label="로그인 중" />}
        </div>
      ) : (
        <div className="card" role="alert">
          <p className="ink" style={{ fontWeight: 700 }}>
            {err.msg}
          </p>
          {err.hint && (
            <p className="small muted" style={{ marginTop: 6 }}>
              {err.hint}
            </p>
          )}
        </div>
      )}
      {(err || !deep) && (
        <div className="stack" style={{ marginTop: 12 }}>
          <button className="btn primary full" type="button" onClick={() => (useStore.setState({ deepOAuth: null }), s.go('login'))}>
            로그인 화면으로
          </button>
          <button className="btn full" type="button" onClick={() => (useStore.setState({ deepOAuth: null }), s.go(homeScreen(s)))}>
            로그인 없이 둘러보기
          </button>
        </div>
      )}
    </section>
  )
}
