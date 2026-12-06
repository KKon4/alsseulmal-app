import { ChipsMulti, ChipsSingle } from '../components/Chip'
import { GroupsGate } from '../components/GroupsGate'
import { features } from '../lib/features'
import { useAxis } from '../lib/useAxis'
import { useStore } from '../store'

/** 온보딩 2 (ADR-011): 이전 조직·세대 — 선택. 비우면 서버가 내 집단을 비교 집단으로 둔다 */
export function Onboarding2() {
  const me = useStore((s) => s.me)
  const you = useStore((s) => s.you)
  const setYou = useStore((s) => s.setYou)
  const finish = useStore((s) => s.finishOnboarding)
  const clearResult = useStore((s) => s.clearResult)
  const gens = useAxis('gen')
  const orgs = useAxis('org').filter((o) => !me.orgs.includes(o.code)) // 우리 조직은 비교 대상에서 뺀다
  const langs = useAxis('lang')
  const start = () => {
    finish() // 로그인 상태면 PUT /api/me/groups, 아니면 로그인할 때 올린다
    clearResult()
    const target = useStore.getState().afterOnboarding ?? 'lookup'
    useStore.setState({ afterOnboarding: null })
    useStore.getState().openTerms(target) // 로그인이 필요한 화면이면 로그인 안내로
  }
  return (
    <section className="screen ob active" id="onboarding-2">
      <div className="steps">
        <i className="on"></i>
        <i className="on"></i>
      </div>
      <h2>이전엔 어디 계셨나요?</h2>
      <p className="lead">선택이에요. 이전 조직·세대의 뜻과 비교해 ‘다른 데서는 어떻게 다른지’ 보여 드려요.</p>
      <GroupsGate>
        <div className="group">
          <span className="label ko">이전 조직</span>
          <ChipsMulti name="you-org" options={orgs} value={you.orgs} allowEmpty onChange={(o) => setYou({ ...you, orgs: o })} />
        </div>
        <div className="group">
          <span className="label ko">비교할 세대</span>
          <ChipsSingle name="you-gen" options={gens} value={you.gen} allowEmpty onChange={(gen) => setYou({ ...you, gen })} />
        </div>
        {features.foreign && (
          <div className="group">
            <span className="label ko">국가</span>
            <ChipsSingle name="you-lang" options={langs} value={you.lang} onChange={(lang) => setYou({ ...you, lang })} />
          </div>
        )}
        <div className="foot">
          <button className="btn primary full" type="button" data-go="lookup" onClick={start}>
            시작하기
          </button>
          <button className="btn ghost full" type="button" style={{ marginTop: 8 }} onClick={() => (setYou({ ...you, orgs: [] }), start())}>
            건너뛰기
          </button>
        </div>
      </GroupsGate>
    </section>
  )
}
