// 제품 레이아웃: 폰 프레임·상태 표시줄·데모 패널 없음, 좁으면 하단 탭 / 넓으면 사이드 내비게이션 (탭은 한 벌만)
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { WIDE_QUERY } from '../src/lib/layout'
import { useStore } from '../src/store'
import { loginAs, mockApi, renderApp, resetAll } from './helpers'

const mobileMatch = window.matchMedia
function setWide(wide: boolean) {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: (q: string) => ({ matches: q === WIDE_QUERY ? wide : q.includes('reduce'), media: q, addEventListener() {}, removeEventListener() {} }),
  })
}

beforeEach(() => resetAll({ screen: 'lookup' }))
afterEach(() => Object.defineProperty(window, 'matchMedia', { configurable: true, value: mobileMatch }))

describe('제품 레이아웃', () => {
  it('데모 무대 요소가 없다 (폰 프레임·9:41 상태 표시줄·자동 재생·자막)', () => {
    mockApi({})
    const { container } = renderApp()
    for (const sel of ['#phone', '#statusbar', '#btnDemo', '#btnReset', '#captionbar', '#demoBar', '.stage', '.aside']) {
      expect(container.querySelector(sel), sel).toBeNull()
    }
    expect(screen.queryByText('9:41')).toBeNull()
    expect(container.querySelector('.app main #screens')).not.toBeNull()
  })

  it('좁은 화면: 하단 탭 + 앱바 아이콘, 사이드 내비게이션 없음', () => {
    mockApi({})
    loginAs()
    renderApp()
    expect(screen.getByRole('navigation', { name: '주요 탭' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: '주요 메뉴' })).toBeNull()
    expect(screen.getByRole('button', { name: '마이페이지' })).toBeInTheDocument()
  })

  it('넓은 화면(회원): 사이드 내비게이션 한 벌, 하단 탭·앱바 아이콘은 없다, 내 정보 표시', async () => {
    setWide(true)
    mockApi({})
    loginAs()
    renderApp()
    const side = screen.getByRole('navigation', { name: '주요 메뉴' })
    expect(screen.queryByRole('navigation', { name: '주요 탭' })).toBeNull()
    expect(screen.getAllByRole('button', { name: '설정' })).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: '마이페이지' })).toHaveLength(1)
    expect(within(side).getByRole('button', { name: '찾기' })).toHaveAttribute('aria-current', 'page')
    expect(within(side).queryByRole('button', { name: '번역' })).toBeNull() // 기능 스위치 꺼짐 (ADR-011)
    expect(within(side).queryByRole('button', { name: '질문함' })).toBeNull()
    fireEvent.click(within(side).getByRole('button', { name: '마이페이지' }))
    expect(useStore.getState().screen).toBe('mypage')
    await waitFor(() => expect(screen.getByRole('navigation', { name: '주요 메뉴' }).querySelector('[aria-current="page"]')).toHaveTextContent('마이페이지'))
    expect(await screen.findByText('me@test.local')).toBeInTheDocument()
  })

  it('넓은 화면(비회원): 로그인·회원가입 버튼, 로그인이 필요한 메뉴는 로그인 화면으로', () => {
    setWide(true)
    mockApi({})
    useStore.setState({ tokens: null })
    renderApp()
    const side = screen.getByRole('navigation', { name: '주요 메뉴' })
    expect(within(side).queryByRole('button', { name: '마이페이지' })).toBeNull()
    expect(screen.getByRole('button', { name: '회원가입' })).toBeInTheDocument()
    fireEvent.click(within(side).getByRole('button', { name: '학습' }))
    expect(useStore.getState().screen).toBe('login')
    expect(useStore.getState().afterLogin).toBe('learn')
  })

  it('넓은 화면이어도 로그인·온보딩 같은 화면에는 내비게이션이 없다', () => {
    setWide(true)
    mockApi({})
    useStore.setState({ tokens: null, screen: 'login' })
    const { container } = renderApp()
    expect(container.querySelector('#sidenav')).toBeNull()
    expect(container.querySelector('.app')).toHaveAttribute('data-layout', 'focus')
  })
})
