import { useEffect } from 'react'
import { useStore } from '../store'

export function Splash() {
  const go = useStore((s) => s.go)
  const started = useStore((s) => s.started)
  const autoplay = useStore((s) => s.autoplay)
  const next = started ? 'docs' : 'start'
  useEffect(() => {
    if (autoplay) return
    const t = setTimeout(() => {
      // 딥 링크 등으로 이미 다른 화면이면 건드리지 않는다
      if (useStore.getState().screen === 'splash') go(next)
    }, 1200) // 1.2초 후 자동 이동
    return () => clearTimeout(t)
  }, [autoplay, go, next])
  return (
    <section className="screen center active" id="splash" onClick={() => !autoplay && go(next)}>
      <div>
        <div className="ring" data-nt="">
          말
        </div>
        <div className="mark" data-nt="">
          알쓸<b>말</b>
        </div>
        <div className="tag1">받은 서류, 위험과 기한까지 읽기</div>
        <div className="tag2">계약서·고지서·공문 — 원문 근거와 함께 쉬운 말로</div>
      </div>
    </section>
  )
}
