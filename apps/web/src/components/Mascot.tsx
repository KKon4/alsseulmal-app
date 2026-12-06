import { LoadingDots } from './Card'
import '../styles/mascot.css'

/**
 * 캐릭터 '살피' (팀원 아이디어 → docs/usertest-1128/03-mascot-plan.md).
 * 로고의 기울어진 둥근 네모('말' 타일)를 서류에 붙여 두는 쪽지로 읽고, 앱 아이콘의 점 세 개를 얼굴로 썼다.
 *  · 꾸밈이다 — aria-hidden · 글자 없음 · 누를 수 없음. 말을 보태지 않는다: 이미 있는 한 줄 옆에 서거나 로딩 점 자리를 대신한다 (ADR-017)
 *  · 표정은 위험의 크기를 말하지 않는다 — 등급은 글자와 색이 말한다. 확인할 곳의 항목 줄 · 오류 · 고지에는 두지 않는다 (계획 6장)
 *  · 프로토타입(prototype/v3/mascot.js)과 같은 그림이어야 한다. 아래 도형 표를 고치면 두 곳을 같이 고친다 (tests/mascot.test.tsx 가 대조한다)
 * 끄기: 주소에 ?mascot=0 (다음 사용성 테스트의 비교군, ?mascot=1 로 되돌린다) — 꺼지면 Mascot 은 아무것도 그리지 않고 MascotStatus 는 예전의 점 세 개를 그린다.
 */
export type MascotMood = 'idle' | 'look' | 'reading' | 'done'

/* ---------- 도형 (24×24 눈금, 몸 전체를 로고처럼 -6° 기울인다) — mascot.js 와 같은 값 ---------- */
const BODY = 'M8 2.6h8a5.4 5.4 0 0 1 5.4 5.4v8a5.4 5.4 0 0 1-5.4 5.4H8.6l-6-6V8A5.4 5.4 0 0 1 8 2.6z' // 둥근 네모 쪽지 — 왼쪽 아래 귀퉁이가 접혔다
const FOLD = 'M2.6 15.4h3.8a2.2 2.2 0 0 1 2.2 2.2v3.8z' // 접힌 귀퉁이 (작게 보면 말풍선의 꼬리처럼 읽힌다)
const DOT_R = 1.5
/* 표정 = 점(눈 · 읽는 중의 점 셋)과 선(입 · 눈웃음). 넷뿐이다 — 놀람 · 걱정 · 슬픔 · 화남은 만들지 않는다 */
const FACES: Record<MascotMood, { dots: [number, number][]; line: string }> = {
  idle: { dots: [[9, 10.4], [15, 10.4]], line: 'M10.3 14.4q1.7 1.2 3.4 0' }, // 기본: 눈 + 얕은 미소 — 아직 아무것도 판단하지 않은 자리(빈 상태)
  look: { dots: [[10.8, 11.2], [16.8, 11.2]], line: '' }, // 살핌: 글 쪽을 보는 눈만 — 입이 없다(판단을 말하지 않는다)
  reading: { dots: [[7.6, 12], [12, 12], [16.4, 12]], line: '' }, // 읽는 중: 앱 아이콘의 점 세 개가 차례로 깜빡인다
  done: { dots: [], line: 'M7.6 11.1q1.4-1.9 2.8 0M13.6 11.1q1.4-1.9 2.8 0M10 14.2q2 1.8 4 0' }, // 마침: 눈웃음 — 사용자가 해낸 일에만. 점검 결과에는 쓰지 않는다
}

/* ---------- 켜고 끄기: ?mascot=0 / ?mascot=1 — 새로 고쳐도 같은 쪽에 남도록 창(세션)에 적어 둔다.
   store.go() 가 주소의 쿼리를 지우므로 모듈을 불러올 때 한 번만 읽는다 (lib/layout.ts 의 DEMO_MODE 와 같은 이유) ---------- */
const KEY = 'alss.mascot'
function readSwitch(): boolean {
  if (typeof window === 'undefined') return true
  const m = /[?&]mascot=([01])(?:&|#|$)/.exec(window.location.search)
  let v: string | null = m ? m[1] : null
  try {
    if (v !== null) sessionStorage.setItem(KEY, v)
    else v = sessionStorage.getItem(KEY)
  } catch {
    /* 저장소를 못 쓰는 창에서는 주소의 값만 본다 */
  }
  return v !== '0'
}
const ON = readSwitch()

/** 캐릭터. mood 를 모르면 기본 표정, size 는 한 변의 px(기본 24) */
export function Mascot({ mood = 'idle', size = 24, className }: { mood?: MascotMood; size?: number; className?: string }) {
  if (!ON) return null
  const name: MascotMood = Object.prototype.hasOwnProperty.call(FACES, mood) ? mood : 'idle'
  const face = FACES[name]
  const px = size > 0 ? size : 24
  return (
    <svg className={'mascot' + (className ? ' ' + className : '')} data-mood={name} viewBox="0 0 24 24" width={px} height={px} aria-hidden="true" focusable="false">
      <g transform="rotate(-6 12 12)" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
        <path className="mascot-body" strokeWidth="1.8" d={BODY} />
        <path className="mascot-fold" fill="currentColor" stroke="none" d={FOLD} />
        {face.dots.map(([cx, cy]) => (
          <circle key={cx} className="mascot-dot" fill="currentColor" stroke="none" cx={cx} cy={cy} r={DOT_R} />
        ))}
        {face.line && <path className="mascot-line" strokeWidth="1.6" d={face.line} />}
      </g>
    </svg>
  )
}

/** 읽는 중 표시 — 로딩 점 세 개(LoadingDots)가 있던 자리(높이 44px)를 그대로 쓴다. label 은 화면에 보이지 않고 보조 기술이 읽는다 */
export function MascotStatus({ label, size = 32 }: { label: string; size?: number }) {
  if (!ON) return <LoadingDots label={label} />
  return (
    <div className="mascot-status" role="status" aria-label={label}>
      <Mascot mood="reading" size={size} />
    </div>
  )
}
