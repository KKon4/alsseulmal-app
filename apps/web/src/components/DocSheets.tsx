import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api/client'
import { SEVERITY, track, VIEWPOINT } from '../lib/docs'
import { useMe } from '../lib/useMe'
import { qk } from '../queryClient'
import { useStore } from '../store'
import { LoadingDots } from './Card'
import { ExcerptLegend } from './Excerpt'
import { CameraIcon } from './Icons'
import { Sheet } from './Sheet'

/* 유저테스트(2026-11-28)에서 나온 물음에 답하는 자리들 — docs/usertest-1128/02-improvement-plan.md
   · 내 서류는 어떻게 되나요? (R7·R8: 개인정보가 걱정된다)      → PrivacyLine · PrivacySheet
   · 어떻게 찾았나요?        (R4·R6·R12: 기준이 궁금하다)      → HowSheet
   · 서명 전에 볼 것          (R12: 서류가 없어도 볼 것이 필요하다) → GuideSheet
   · 이용 순서                (R2·R6: 처음에 무엇을 하는 곳인지)   → Steps */

const LockIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="5" y="11" width="14" height="9" rx="2" />
    <path d="M8 11V8a4 4 0 0 1 8 0v3" />
  </svg>
)

/** 넣는 자리 바로 옆의 한 줄: 내 서류가 어떻게 되는지. 누르면 자세히 */
export function PrivacyLine() {
  const authed = useStore((s) => !!s.tokens)
  const saveOriginal = !!useMe().data?.save_original
  const [open, setOpen] = useState(false)
  const line = !authed ? '로그인 전에는 서류를 저장하지 않아요' : saveOriginal ? '‘원문 저장’을 켜 두어 원문도 저장돼요' : '원문은 저장하지 않아요 · 결과와 기한만 남겨요'
  return (
    <>
      <button
        className="privacy"
        type="button"
        onClick={() => {
          track('privacy_open', { authed })
          setOpen(true)
        }}
      >
        <LockIcon />
        <span>{line}</span>
        <span className="chev" aria-hidden="true">
          ›
        </span>
      </button>
      {open && <PrivacySheet onClose={() => setOpen(false)} />}
    </>
  )
}

export function PrivacySheet({ onClose }: { onClose: () => void }) {
  return (
    <Sheet title="내 서류는 어떻게 되나요?" onClose={onClose} id="privacySheet">
      <div className="how">
        <ul className="plain">
          <li>
            <b>원문은 저장하지 않아요.</b> 점검 결과와 기한만 남겨요 (설정에서 ‘원문 저장’을 켠 경우에만 원문도 저장해요).
          </li>
          <li>
            <b>사진·PDF는 글자만 읽고 바로 지워요.</b> 글 파일·워드·한글 파일은 이 기기에서 읽어요.
          </li>
          <li>
            <b>점검은 서버에서 해요.</b> 서류의 글을 보내 점검하고, 원문 문장(발췌)은 서류를 넣은 이 기기에만 남겨요.
          </li>
          <li>AI에 보낼 때는 주민등록번호·전화·계좌번호를 가려요.</li>
          <li>로그인하지 않으면(체험) 서류도 결과도 저장하지 않아요.</li>
          <li>서류를 지우면 확인할 곳과 기한 카드도 함께 지워져요.</li>
        </ul>
      </div>
    </Sheet>
  )
}

/** 어떻게 찾았나요? — 무엇으로 찾는지 · 등급의 뜻 · 근거와 확신도 · 누구 입장인지 · 아직 못 하는 것 · 원문의 색 표시 */
export function HowSheet({ docType, onClose }: { docType?: string; onClose: () => void }) {
  const rules = useQuery({ queryKey: qk.docTypes, queryFn: api.docTypes, staleTime: 3600_000 }).data?.rules
  const lang = useStore((s) => s.docLang)
  const vp = docType ? VIEWPOINT[docType] : ''
  return (
    <Sheet title="어떻게 찾았나요?" onClose={onClose} id="howSheet">
      <div className="how">
        <h4 className="term-h">무엇으로 찾나요</h4>
        <p>{`${rules ? `사람이 미리 써 둔 점검 규칙 ${rules}개로 먼저 찾아요.` : '사람이 미리 써 둔 점검 규칙으로 먼저 찾아요.'} 그 뒤에 AI가 쉬운 설명을 덧붙이고, 원문과 맞지 않는 AI의 답은 버려요.`}</p>
        <h4 className="term-h">등급의 뜻</h4>
        <ul className="sevlist">
          <li>
            <span className={'tag ' + SEVERITY.high.cls}>{SEVERITY.high.label}</span>
            <span>돈이나 권리를 잃을 수 있는 곳 — 서명·납부 전에 꼭 확인하세요</span>
          </li>
          <li>
            <span className={'tag ' + SEVERITY.mid.cls}>{SEVERITY.mid.label}</span>
            <span>나에게 불리할 수 있는 곳 — 물어보고 정하세요</span>
          </li>
          <li>
            <span className={'tag ' + SEVERITY.low.cls}>{SEVERITY.low.label}</span>
            <span>알고 넘어가면 되는 곳</span>
          </li>
          <li>
            <span className={'tag ' + SEVERITY.info.cls}>{SEVERITY.info.label}</span>
            <span>놓치기 쉬운 절차와 사실</span>
          </li>
        </ul>
        <h4 className="term-h">근거와 확신도</h4>
        <p>항목을 펴면 원문의 그 문장과 근거(조항·법령)가 함께 나와요. 확신도는 규칙이 그 문장에 얼마나 분명히 들어맞는지예요 — 낮으면 “전문가 확인 필요”로 표시해요.</p>
        {vp && (
          <>
            <h4 className="term-h">누구 입장에서 보나요</h4>
            <p>{`${vp}. 그 사람을 지키는 조항을 기준으로 살펴요.`}</p>
          </>
        )}
        {lang !== 'ko' && (
          <>
            <h4 className="term-h">발췌의 번역</h4>
            <p id="howTranslation">원문 아래의 번역은 AI가 옮긴 참고용이에요. 숫자·날짜·금액과 부정 표현(않는다·없다)이 원문과 같은지 확인한 번역만 보여 주고, 다르면 숨겨요. 기준은 언제나 한국어 원문이에요.</p>
          </>
        )}
        <h4 className="term-h">아직 못 하는 것</h4>
        <p>규칙과 근거는 전문가 검수 전이에요. 이 조항이 다른 계약에서 얼마나 흔한지, 반드시 고쳐야 하는지는 알려 드리지 못해요 — 중요한 결정은 전문가에게 확인하세요.</p>
        <h4 className="term-h">원문의 색 표시</h4>
        <ExcerptLegend />
      </div>
    </Sheet>
  )
}

/** 서명 전에 볼 것 — 서류가 없어도, 종류를 고르면 그 종류의 체크가 나온다. 내용은 서버의 유형별 체크리스트 그대로 */
export function GuideSheet({ onClose }: { onClose: () => void }) {
  const segment = useStore((s) => s.segment)
  const openDocNew = useStore((s) => s.openDocNew)
  const q = useQuery({ queryKey: qk.docTypes, queryFn: api.docTypes, staleTime: 3600_000 })
  const [picked, setPicked] = useState(segment === 'B' ? 'labor_contract' : 'lease')
  const types = (q.data?.types ?? []).filter((t) => t.checklist.length > 0)
  const cur = types.find((t) => t.code === picked) ?? types[0]
  return (
    <Sheet title="서명 전에 볼 것" onClose={onClose} id="guideSheet">
      {q.isLoading && <LoadingDots label="불러오는 중" />}
      {q.isError && <p className="small muted">지금은 불러오지 못했어요. 서류를 넣으면 그 서류에 맞는 체크가 나와요.</p>}
      {cur && (
        <>
          <div className="chips hscroll" role="radiogroup" aria-label="서류 종류" id="guideTypes">
            {types.map((t) => (
              <button
                key={t.code}
                className={'chip' + (t.code === cur.code ? ' on' : '')}
                type="button"
                role="radio"
                aria-checked={t.code === cur.code}
                data-type={t.code}
                onClick={() => {
                  setPicked(t.code)
                  track('guide_type', { doc_type: t.code })
                }}
              >
                {t.label}
              </button>
            ))}
          </div>
          <ol className="guide" id="guideList">
            {cur.checklist.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ol>
          <p className="small muted" style={{ marginTop: 10 }}>
            종류마다 공통으로 볼 것이에요. 서류를 넣으면 그 서류에서 실제로 확인할 곳을 찾아 드려요.
          </p>
        </>
      )}
      <button
        className="btn primary full adddoc"
        type="button"
        style={{ marginTop: 12 }}
        onClick={() => {
          onClose()
          openDocNew('guide')
        }}
      >
        <CameraIcon />
        <span>서류 넣기</span>
      </button>
    </Sheet>
  )
}

/** 이용 순서 — 세 걸음 그림 */
export function Steps() {
  const arrow = (key: string) => (
    <li key={key} className="step-arrow" aria-hidden="true">
      →
    </li>
  )
  return (
    <ol className="steps" id="howSteps" aria-label="이용 순서">
      <li>
        <span className="step-n">1</span>
        <span>서류 넣기</span>
      </li>
      {arrow('a1')}
      <li>
        <span className="step-n">2</span>
        <span>확인할 곳</span>
      </li>
      {arrow('a2')}
      <li>
        <span className="step-n">3</span>
        <span>기한 알림</span>
      </li>
    </ol>
  )
}
