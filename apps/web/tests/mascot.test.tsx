// 캐릭터 '살피' (components/Mascot.tsx · 계획 docs/usertest-1128/03-mascot-plan.md)
//  · 꾸밈으로만 그린다 — aria-hidden · 글자 없음 · 누를 수 없음 · 색을 박아 두지 않는다
//  · 표정은 넷(기본 · 살핌 · 읽는 중 · 마침) — 살핌에는 입이 없다
//  · 읽는 중 표시(MascotStatus)는 로딩 점의 자리(role="status")를 그대로 쓴다
//  · 주소에 ?mascot=0 이면 그리지 않는다 (다음 사용성 테스트의 비교군)
//  · 프로토타입(prototype/v3/mascot.js · mascot.css)과 같은 그림 · 같은 스타일이다
import { render, screen } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { Mascot, MascotStatus, type MascotMood } from '../src/components/Mascot'

// 견줄 파일 셋을 글자 그대로 읽는다. `?raw` 로는 못 읽는다 — 테스트 설정(css: false)이 CSS 를 빈 글로 바꿔 '둘 다 비어서 같다'가 된다.
// 이 패키지에는 Node 타입(@types/node)이 없어 importActual 에 필요한 모양만 적어 준다
let protoJs = ''
let protoCss = ''
let appCss = ''
beforeAll(async () => {
  const fs = await vi.importActual<{ readFileSync(file: URL, encoding: 'utf8'): string }>('node:fs')
  const read = (rel: string) => fs.readFileSync(new URL(rel, import.meta.url), 'utf8')
  protoJs = read('../../../prototype/v3/mascot.js')
  protoCss = read('../../../prototype/v3/mascot.css')
  appCss = read('../src/styles/mascot.css')
})

/** 표정마다 얼굴에 있어야 하는 것. 표정을 더하거나 빼면 여기서 타입 오류가 난다 (tsc) — 프로토타입의 목록과도 견준다 */
const MOODS: Record<MascotMood, { dots: number; line: boolean }> = {
  idle: { dots: 2, line: true }, // 눈 + 얕은 미소
  look: { dots: 2, line: false }, // 눈만 — 입이 없다
  reading: { dots: 3, line: false }, // 앱 아이콘의 점 세 개
  done: { dots: 0, line: true }, // 눈웃음
}
const NAMES = Object.keys(MOODS) as MascotMood[]
const SIZES = [20, 24, 32, 48]

type ProtoMascot = ((mood?: string, size?: number, cls?: string) => string) & { status: (label: string, size?: number) => string; MOODS: string[]; on: () => boolean }
/** 프로토타입의 mascot.js 를 그대로 돌린다 (ALSS 에 붙는 ES5 스크립트 — 주소와 세션 저장소는 이 창의 것을 읽는다) */
function loadProto(): ProtoMascot {
  const ALSS: { mascot?: ProtoMascot } = {}
  new Function('ALSS', protoJs)(ALSS)
  if (!ALSS.mascot) throw new Error('prototype/v3/mascot.js 가 ALSS.mascot 을 등록하지 않았다')
  return ALSS.mascot
}
/** 요소를 '태그 · 정렬한 속성 · 자식'으로 풀어 쓴다 — 속성 순서와 직렬화 차이는 무시하고 그림이 같은지만 본다 */
function shape(el: Element): unknown {
  return [el.tagName.toLowerCase(), [...el.attributes].map((a) => `${a.name}=${a.value}`).sort(), [...el.children].map(shape)]
}
function fromHtml(html: string): Element {
  const host = document.createElement('div')
  host.innerHTML = html
  expect(host.children).toHaveLength(1)
  return host.children[0]
}
const svgOf = (container: HTMLElement) => container.querySelector('svg.mascot') as SVGSVGElement
const bytes = (s: string) => new TextEncoder().encode(s).length
const noComments = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, '')

afterEach(() => {
  window.history.replaceState(null, '', '/')
  sessionStorage.removeItem('alss.mascot')
  vi.resetModules()
})

describe('Mascot — 꾸밈으로만 그린다', () => {
  it('보조 기술에 보이지 않고, 글자가 없고, 누를 수 없다', () => {
    const { container } = render(<Mascot />)
    const svg = svgOf(container)
    expect(svg).not.toBeNull()
    expect(svg.getAttribute('aria-hidden')).toBe('true')
    expect(svg.getAttribute('focusable')).toBe('false')
    expect(svg.hasAttribute('role')).toBe(false)
    expect(svg.hasAttribute('tabindex')).toBe(false)
    expect(svg.textContent).toBe('')
    expect(svg.querySelector('text,tspan,title,desc,foreignObject')).toBeNull()
    expect(screen.queryByRole('img')).toBeNull()
    expect(container.querySelector('a,button,[tabindex],[onclick]')).toBeNull()
  })

  it('색을 박아 두지 않는다 — currentColor 와 CSS 토큰으로만 칠한다 (밝은·어두운 테마). 바깥 자원도 쓰지 않는다', () => {
    for (const mood of NAMES) {
      const { container, unmount } = render(<Mascot mood={mood} />)
      const html = svgOf(container).outerHTML
      expect(html).toContain('currentColor')
      expect(html).not.toMatch(/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(/i)
      expect(html).not.toMatch(/style=|href=|url\(|<image|<use|<script/i)
      unmount()
    }
  })
})

describe('Mascot — 표정은 넷', () => {
  it.each(NAMES)('%s: 얼굴의 점과 선', (mood) => {
    const { container } = render(<Mascot mood={mood} />)
    const svg = svgOf(container)
    expect(svg.getAttribute('data-mood')).toBe(mood)
    expect(svg.querySelectorAll('.mascot-dot')).toHaveLength(MOODS[mood].dots)
    expect(svg.querySelectorAll('.mascot-line')).toHaveLength(MOODS[mood].line ? 1 : 0)
    expect(svg.querySelectorAll('.mascot-body')).toHaveLength(1)
    expect(svg.querySelectorAll('.mascot-fold')).toHaveLength(1)
  })

  it('살핌(look)에는 입이 없다 — 눈만 글 쪽(오른쪽)으로 옮겨 있다', () => {
    const idle = svgOf(render(<Mascot mood="idle" />).container)
    const look = svgOf(render(<Mascot mood="look" />).container)
    expect(look.querySelector('.mascot-line')).toBeNull()
    const xs = (svg: SVGSVGElement) => [...svg.querySelectorAll('.mascot-dot')].map((d) => Number(d.getAttribute('cx')))
    expect(xs(look)[0]).toBeGreaterThan(xs(idle)[0])
    expect(xs(look)[1]).toBeGreaterThan(xs(idle)[1])
  })

  it('몸과 접힌 귀퉁이는 어느 표정에서나 같다 — 바뀌는 것은 얼굴뿐이다', () => {
    const parts = NAMES.map((mood) => {
      const { container, unmount } = render(<Mascot mood={mood} />)
      const svg = svgOf(container)
      const out = [svg.querySelector('.mascot-body')?.getAttribute('d'), svg.querySelector('.mascot-fold')?.getAttribute('d'), svg.querySelector('g')?.getAttribute('transform')].join('|')
      unmount()
      return out
    })
    expect(new Set(parts).size).toBe(1)
    expect(parts[0]).toContain('rotate(-6 12 12)') // 로고와 같은 기울기
  })

  it('표정을 주지 않거나 모르는 표정이 오면 기본 표정이다', () => {
    expect(svgOf(render(<Mascot />).container).getAttribute('data-mood')).toBe('idle')
    expect(svgOf(render(<Mascot mood={'angry' as MascotMood} />).container).getAttribute('data-mood')).toBe('idle')
    expect(svgOf(render(<Mascot mood={'toString' as MascotMood} />).container).getAttribute('data-mood')).toBe('idle')
  })
})

describe('Mascot — 크기', () => {
  it('기본 24px, size 를 주면 그 크기 (눈금은 늘 24×24)', () => {
    const base = svgOf(render(<Mascot />).container)
    expect([base.getAttribute('width'), base.getAttribute('height'), base.getAttribute('viewBox')]).toEqual(['24', '24', '0 0 24 24'])
    for (const size of SIZES) {
      const { container, unmount } = render(<Mascot mood="look" size={size} />)
      const svg = svgOf(container)
      expect([svg.getAttribute('width'), svg.getAttribute('height'), svg.getAttribute('viewBox')]).toEqual([String(size), String(size), '0 0 24 24'])
      unmount()
    }
  })

  it('0 이하·숫자가 아닌 크기는 24px 로 그린다', () => {
    for (const bad of [0, -8, Number.NaN]) {
      const { container, unmount } = render(<Mascot size={bad} />)
      expect(svgOf(container).getAttribute('width')).toBe('24')
      unmount()
    }
  })

  it('className 을 덧붙일 수 있다', () => {
    expect(svgOf(render(<Mascot className="at-title" />).container).getAttribute('class')).toBe('mascot at-title')
  })
})

describe('MascotStatus — 읽는 중 표시', () => {
  it('role="status" 와 이름표를 가진 틀 안에 읽는 중 표정(32px)을 그린다 — 화면에 글자를 보태지 않는다', () => {
    render(<MascotStatus label="서류를 점검하는 중" />)
    const box = screen.getByRole('status', { name: '서류를 점검하는 중' })
    expect(box).toHaveClass('mascot-status')
    expect(box.textContent).toBe('')
    const svg = box.querySelector('svg.mascot')
    expect(svg?.getAttribute('data-mood')).toBe('reading')
    expect(svg?.getAttribute('width')).toBe('32')
    expect(svg?.querySelectorAll('.mascot-dot')).toHaveLength(3)
  })

  it('크기를 바꿀 수 있다', () => {
    render(<MascotStatus label="PDF에서 글자를 읽는 중…" size={24} />)
    expect(screen.getByRole('status', { name: 'PDF에서 글자를 읽는 중…' }).querySelector('svg.mascot')?.getAttribute('width')).toBe('24')
  })
})

describe('프로토타입(prototype/v3)과 같은 그림', () => {
  it('두 파일을 읽었다', () => {
    expect(protoJs).toContain('A.mascot = mascot')
    expect(bytes(protoCss)).toBeGreaterThan(500)
    expect(bytes(appCss)).toBeGreaterThan(500)
  })

  it('표정의 목록이 같다', () => {
    expect(loadProto().MOODS).toEqual(NAMES)
  })

  it('표정 × 크기마다 요소와 속성이 하나도 다르지 않다', () => {
    const proto = loadProto()
    for (const mood of NAMES) {
      for (const size of SIZES) {
        const { container, unmount } = render(<Mascot mood={mood} size={size} />)
        expect(shape(svgOf(container)), `${mood} ${size}px`).toEqual(shape(fromHtml(proto(mood, size))))
        unmount()
      }
    }
  })

  it('기본값 · 모르는 표정 · className · 읽는 중 표시도 같다', () => {
    const proto = loadProto()
    expect(shape(svgOf(render(<Mascot />).container))).toEqual(shape(fromHtml(proto())))
    expect(shape(svgOf(render(<Mascot mood={'angry' as MascotMood} size={0} />).container))).toEqual(shape(fromHtml(proto('angry', 0))))
    expect(shape(svgOf(render(<Mascot mood="done" size={20} className="x" />).container))).toEqual(shape(fromHtml(proto('done', 20, 'x'))))
    const { container } = render(<MascotStatus label={'“읽는” <중> & …'} />)
    expect(shape(container.children[0])).toEqual(shape(fromHtml(proto.status('“읽는” <중> & …'))))
    const sized = render(<MascotStatus label="읽는 중" size={24} />).container
    expect(shape(sized.children[0])).toEqual(shape(fromHtml(proto.status('읽는 중', 24))))
  })

  it('스타일 파일이 같다 (styles/mascot.css = prototype/v3/mascot.css)', () => {
    expect(appCss).toBe(protoCss)
  })

  it('스타일: 토큰으로 칠하고, 움직이는 것은 읽는 중의 점뿐이며, 움직임을 줄인 환경에서는 멈춘다', () => {
    const css = noComments(appCss)
    expect(css).toContain('color:var(--accent,')
    expect(css).toContain('fill:var(--accent-soft,')
    expect(css.match(/animation:mascot-blink/g)).toHaveLength(1)
    // 깜빡임을 거는 규칙과 멈추는 규칙의 선택자가 같아야 한다 — 약한 선택자로 쓰면 멈추지 않는다 (미리보기에서 실제로 겪었다)
    const blink = '.mascot[data-mood="reading"] .mascot-dot{animation:'
    expect(css).toContain(blink + 'mascot-blink 1s infinite}')
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)\{\s*\.mascot\[data-mood="reading"\] \.mascot-dot\{animation:none\}\s*\}/)
    expect(css).not.toMatch(/url\(|@import|@font-face/)
  })

  it('작다 — 프로토타입에 들어가는 두 파일을 합쳐 6KB(6,000바이트)를 넘지 않는다', () => {
    expect(bytes(protoJs) + bytes(protoCss)).toBeLessThan(6000)
  })
})

describe('끄기 — 주소에 ?mascot=0 (비교군)', () => {
  it('실제 앱: 캐릭터를 그리지 않고, 읽는 중 표시는 예전의 점 세 개로 돌아간다. 새로 불러와도 꺼진 채이고 ?mascot=1 로 되돌린다', async () => {
    window.history.replaceState(null, '', '/?mascot=0')
    vi.resetModules()
    const off = await import('../src/components/Mascot')
    const { container } = render(
      <>
        <off.Mascot mood="look" />
        <off.MascotStatus label="서류를 점검하는 중" />
      </>,
    )
    expect(container.querySelector('svg.mascot')).toBeNull()
    const dots = screen.getByRole('status', { name: '서류를 점검하는 중' })
    expect(dots).toHaveClass('loadingdots')
    expect(dots.querySelectorAll('i')).toHaveLength(3)
    expect(sessionStorage.getItem('alss.mascot')).toBe('0')

    // 화면을 옮기면 주소의 쿼리가 지워진다(store.go) — 새로 불러와도 같은 쪽에 남는다
    window.history.replaceState(null, '', '/')
    vi.resetModules()
    const still = await import('../src/components/Mascot')
    expect(render(<still.Mascot />).container.querySelector('svg.mascot')).toBeNull()

    window.history.replaceState(null, '', '/?go=docs&mascot=1')
    vi.resetModules()
    const on = await import('../src/components/Mascot')
    expect(render(<on.Mascot />).container.querySelector('svg.mascot')).not.toBeNull()
    expect(sessionStorage.getItem('alss.mascot')).toBe('1')
  })

  it('프로토타입: 빈 문자열을 돌려준다 (부르는 쪽이 예전의 점 세 개로 돌아간다). 같은 규칙으로 기억하고 되돌린다', () => {
    expect(loadProto().on()).toBe(true)
    window.history.replaceState(null, '', '/?mascot=0')
    const off = loadProto()
    expect([off.on(), off('idle', 24), off.status('서류를 점검하는 중')]).toEqual([false, '', ''])
    window.history.replaceState(null, '', '/')
    expect(loadProto().on()).toBe(false)
    window.history.replaceState(null, '', '/?mascot=1')
    const on = loadProto()
    expect(on.on()).toBe(true)
    expect(on('idle', 24)).toContain('<svg class="mascot"')
  })

  it('다른 값은 스위치로 보지 않는다 (?mascot=2 · ?nomascot=0)', async () => {
    window.history.replaceState(null, '', '/?mascot=2&nomascot=0')
    vi.resetModules()
    const mod = await import('../src/components/Mascot')
    expect(render(<mod.Mascot />).container.querySelector('svg.mascot')).not.toBeNull()
    expect(loadProto().on()).toBe(true)
    expect(sessionStorage.getItem('alss.mascot')).toBeNull()
  })
})
