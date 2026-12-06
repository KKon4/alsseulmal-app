import { ChipsSingle } from '../components/Chip'
import { GroupsGate } from '../components/GroupsGate'
import { useAxis } from '../lib/useAxis'
import { useStore } from '../store'

/** 온보딩 1 (ADR-011): 새로 합류한 조직 1개 (+ 비교용 세대) */
export function Onboarding1() {
  const me = useStore((s) => s.me)
  const setMe = useStore((s) => s.setMe)
  const go = useStore((s) => s.go)
  const gens = useAxis('gen')
  const orgs = useAxis('org')
  return (
    <section className="screen ob active" id="onboarding-1">
      <div className="steps">
        <i className="on"></i>
        <i></i>
      </div>
      <span className="tag" style={{ marginTop: 14 }}>
        용어 · 조직 말 학습 (무료 옵션)
      </span>
      <h2>어느 조직에 새로 합류하셨나요?</h2>
      <p className="lead">그 조직에서 쓰는 뜻을 먼저, 다른 데서는 어떻게 다른지 함께 알려 드려요.</p>
      <GroupsGate>
        <div className="group">
          <span className="label ko">우리 조직</span>
          <ChipsSingle name="me-org" options={orgs} value={me.orgs[0] ?? ''} onChange={(o) => setMe({ ...me, orgs: [o] })} />
        </div>
        <div className="group">
          <span className="label ko">내 세대 (비교용)</span>
          <ChipsSingle name="me-gen" options={gens} value={me.gen} onChange={(gen) => setMe({ ...me, gen })} />
        </div>
        <div className="foot">
          <button className="btn primary full" type="button" data-go="onboarding-2" disabled={!me.orgs[0]} onClick={() => go('onboarding-2')}>
            다음
          </button>
          <button className="btn ghost full" type="button" style={{ marginTop: 8 }} onClick={() => go('docs')}>
            문서로 돌아가기
          </button>
        </div>
      </GroupsGate>
    </section>
  )
}
