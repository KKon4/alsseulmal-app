import { useEffect } from 'react'
import { HELPLINES, PLANS, track } from '../lib/docs'
import { features } from '../lib/features'
import { useStore } from '../store'
import { Sheet } from './Sheet'

/**
 * 요금 안내 — BMC 수익원 [추정]. 결제는 없다: MVP2에서 지불의사를 재기 위한 화면(관심 버튼 = pass_interest).
 * A 계약 안전 점검 패스 9,900원/건 · 계약 생애주기 패스 19,900원 / B 사업주 구독 월 19,900원
 */
export function PricingSheet({ onClose }: { onClose: () => void }) {
  const segment = useStore((s) => s.segment)
  const showToast = useStore((s) => s.showToast)
  useEffect(() => {
    track('pass_view', { segment: segment || null })
  }, [segment])
  const plans = [...PLANS].sort((a, b) => Number(b.seg === segment) - Number(a.seg === segment))
  return (
    <Sheet title="요금 안내 (준비 중)" onClose={onClose} id="pricingSheet">
      <p className="small muted">아직 결제는 없어요. 지금은 모두 무료로 써 볼 수 있고, 아래 가격은 출시 전 예상값이에요.</p>
      <div className="stack" style={{ marginTop: 12 }}>
        {plans.map((p) => (
          <div key={p.code} className="card plan" data-plan={p.code}>
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <b className="ink">{p.name}</b>
              <span className="tag">{p.seg === 'A' ? '임차인' : '사업주'}</span>
            </div>
            <div className="plan-price">
              {p.price} <span className="tag yellow">추정</span>
            </div>
            <p className="small">{p.desc}</p>
            <button
              className="btn soft full sm"
              type="button"
              style={{ marginTop: 8 }}
              onClick={() => {
                track('pass_interest', { plan: p.code, segment: segment || null })
                showToast('알려 드릴게요 · 관심을 남겨 주셔서 고마워요')
              }}
            >
              출시되면 알려 주세요
            </button>
          </div>
        ))}
      </div>
      {features.o1 && (
        <p className="small muted" style={{ marginTop: 12 }}>
          조직 말 학습(용어 탭)은 계속 무료예요.
        </p>
      )}
    </Sheet>
  )
}

/** 전문가 확인 필요 → 어디에 물어볼지 (인계). 검수단이 생기기 전까지는 공공 상담 창구를 안내한다 */
export function ExpertSheet({ title, onClose }: { title?: string; onClose: () => void }) {
  const segment = useStore((s) => s.segment)
  useEffect(() => {
    track('expert_help', { segment: segment || null })
  }, [segment])
  const lines = HELPLINES.filter((h) => h.seg === 'AB' || !segment || h.seg === segment)
  return (
    <Sheet title="전문가에게 확인하기" onClose={onClose} id="expertSheet">
      <p className="small">
        {`${title ? `“${title}”은(는) ` : '이 항목은 '}알쓸말이 확실하게 말하기 어려워요. 원문을 가지고 아래 창구나 가까운 전문가(변호사·세무사·노무사·공인중개사)에게 확인하세요.`}
      </p>
      <div className="list" style={{ marginTop: 12 }}>
        {lines.map((h) => (
          <a key={h.tel} className="item helpline" href={`tel:${h.tel.replace(/-/g, '')}`}>
            <span>
              <b>{h.name}</b>
              <span className="small muted" style={{ display: 'block' }}>
                {h.when}
              </span>
            </span>
            <span className="v">☎ {h.tel}</span>
          </a>
        ))}
      </div>
      <p className="small muted" style={{ marginTop: 12 }}>
        전화번호와 운영 시간은 바뀔 수 있어요. 알쓸말은 정보를 쉽게 풀어 주는 서비스이며 전문 자문·대행이 아니에요.
      </p>
    </Sheet>
  )
}
