import { useRef, useState } from 'react'
import { ChipsSingle } from '../components/Chip'
import { CheckIcon } from '../components/Icons'
import { LANGS, SEGMENTS, track } from '../lib/docs'
import { features } from '../lib/features'
import { nudge } from '../lib/nudge'
import { useStore } from '../store'
import type { DocLang } from '../api/client'

/**
 * 시작 화면 (11주차 피벗, ADR-015): 어떤 서류를 읽는지 — 물음 하나와 고르기 둘.
 *  · 맨 위에 언어 고르기 — 기기의 언어가 한국어가 아니면 영어로 시작한다 (유저테스트 2026-11-28, R4·R5: 외국인에게 첫 화면부터 한국어였다)
 *  · 고르는 것은 사람(임차인·사업주)이 아니라 서류의 묶음 — 근로계약서는 일하는 사람도 받는다 (R12)
 *  · 설명 수준은 기본값(쉬운 말)이 있으니 여기서 묻지 않는다 — 서류 넣기·설정에서 바꾼다
 *  · 고르지 않고 '시작하기'를 누르면 아무 일도 없는 것처럼 두지 않는다 — 무엇을 골라야 하는지 그 자리에서 알려 주고 고를 곳을 짚는다 (ADR-017)
 * 조직 말 학습(옵션 모듈 O1)은 기능 스위치 `o1` 이 켜진 빌드에서만 안내한다 — 기본 빌드에는 그 말이 나오지 않는다 (ADR-016).
 */
export function Start() {
  const s = useStore()
  const [asked, setAsked] = useState(false) // 고르지 않고 시작하기를 눌렀다
  const segsRef = useRef<HTMLDivElement | null>(null)
  const need = asked && !s.segment
  const begin = () => {
    if (!s.segment) {
      setAsked(true)
      nudge(segsRef.current)
      segsRef.current?.querySelector<HTMLElement>('.segcard')?.focus()
      return
    }
    track('segment_set', { segment: s.segment, lang: s.docLang, level: s.docLevel })
    s.finishStart()
    s.go('docs')
  }
  return (
    <section className="screen ob active" id="start">
      <div className="langbar-wrap" id="startLang">
        <ChipsSingle name="doc-lang" label="언어 · Language" nt lg={false} options={LANGS} value={s.docLang} onChange={(l) => s.setDocPrefs({ lang: l as DocLang })} />
      </div>
      <h2>어떤 서류를 읽으시나요?</h2>
      {/* 흔드는 표시(nudge)는 바깥 틀에 붙인다 — 안쪽은 React 가 class 를 다시 쓰므로 붙여도 지워진다 */}
      <div className="group" ref={segsRef}>
        <div className={'segs' + (need ? ' missing' : '')} role="radiogroup" aria-label="읽는 서류" id="startSegs">
          {SEGMENTS.map((g) => (
            <button key={g.code} type="button" role="radio" aria-checked={s.segment === g.code} className={'segcard' + (s.segment === g.code ? ' on' : '')} data-segment={g.code} onClick={() => s.setSegment(g.code)}>
              <span className="pick" aria-hidden="true">
                {s.segment === g.code && <CheckIcon />}
              </span>
              <span className="segtext">
                <b>{g.head}</b>
                <span>{g.sub}</span>
              </span>
            </button>
          ))}
        </div>
      </div>
      <p className="small muted" id="startWhy" style={{ marginTop: 10 }}>
        고른 쪽의 예시와 기한을 먼저 보여 드려요 · 설정에서 바꿀 수 있어요
      </p>
      <div className="foot">
        {need && (
          <p className="needmsg" id="startHint" role="alert">
            읽는 서류를 먼저 골라 주세요
          </p>
        )}
        {/* 아직 고르지 않았으면 흐리게만 한다 — 눌리고, 누르면 이유를 알려 준다 */}
        <button className="btn primary full" type="button" id="btnStart" data-ready={String(!!s.segment)} onClick={begin}>
          시작하기
        </button>
        {!s.tokens && (
          <button className="btn ghost full" type="button" onClick={() => s.requireLogin(undefined, '로그인하면 저장한 서류와 기한 카드를 이어서 볼 수 있어요')}>
            이미 계정이 있어요
          </button>
        )}
      </div>
      <p className="small muted" style={{ marginTop: 16 }}>
        알쓸말은 정보를 쉽게 풀어 주는 서비스이며 전문 자문·대행이 아니에요.{features.o1 && ' 조직 말 학습(용어)은 무료 옵션으로 계속 쓸 수 있어요.'}
      </p>
    </section>
  )
}
