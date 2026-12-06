import { useRef, useState, type ReactNode } from 'react'
import { startDemo, type DemoHandle } from '../lib/demo'
import { useStore } from '../store'
import { TabBar } from './TabBar'
import { Toast } from './Toast'

/** 데모 무대 (?demo=1): 390×820 폰 프레임 + 자동 재생·자막. 제품 화면은 AppShell */
export function PhoneShell({ tab, showTabs, children }: { tab: string; showTabs: boolean; children: ReactNode }) {
  const caption = useStore((s) => s.caption)
  const autoplay = useStore((s) => s.autoplay)
  const [progress, setProgress] = useState(0)
  const demo = useRef<DemoHandle | null>(null)

  const play = () => {
    demo.current?.cancel()
    setProgress(0)
    demo.current = startDemo((i, n) => setProgress(Math.round((i / n) * 100)))
  }
  const stop = () => {
    demo.current?.cancel()
    demo.current = null
    useStore.getState().setCaption('데모를 중지했어요. 직접 눌러 보세요.')
  }
  const reset = () => {
    demo.current?.cancel()
    demo.current = null
    const s = useStore.getState()
    s.resetDemoState()
    useStore.setState({ started: false, segment: '', loginNotice: null, afterLogin: null }) // 시작 화면(누구의 서류인가)부터 다시
    s.go('splash')
  }

  return (
    <>
      <div id="demoBar" hidden={!autoplay} style={{ width: progress + '%' }}></div>
      <div className="stage">
        <div className="aside">
          <div className="eyebrow">받은 서류, 위험과 기한까지 읽기</div>
          <div className="caption">알쓸말 웹 — 실제 규칙·AI·글자 인식으로 동작합니다</div>
          <div className="ctrl">
            {!autoplay ? (
              <button className="btn primary" id="btnDemo" type="button" onClick={play}>
                ▶ 데모 자동 재생 <span className="dur">(약 45초~)</span>
              </button>
            ) : (
              <button className="btn" id="btnStop" type="button" onClick={stop}>
                ■ 중지
              </button>
            )}
            <button className="btn" id="btnReset" type="button" onClick={reset}>
              ↺ 처음으로
            </button>
          </div>
          <div className="hint">
            자동 재생은 실제 화면과 API를 순서대로 진행해요. 로그인 전이면 데모용 계정을 잠깐 만들어 쓰고, 끝나면 원래 상태로 돌아가요. AI 응답 속도에 따라 45초보다 길어질 수 있어요.
          </div>
        </div>

        <div className="phone-col">
          <div className="phone" id="phone">
            <div className="statusbar" id="statusbar">
              <span>9:41</span>
              <span className="sig">
                <span className="dots">
                  <i></i>
                  <i></i>
                  <i></i>
                  <i></i>
                </span>
                <span className="batt"></span>
              </span>
            </div>
            <div className="screens" id="screens">
              {children}
              <Toast />
            </div>
            {showTabs && <TabBar active={tab} />}
          </div>
          <div className="captionbar" id="captionbar" aria-live="polite">
            {caption}
          </div>
        </div>
      </div>
    </>
  )
}
