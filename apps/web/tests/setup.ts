import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { resetI18n } from '../src/lib/i18n'

// jsdom 의 기기 언어는 en-US 다 — 설명 언어의 기본값이 기기 언어를 따르므로(store.deviceDocLang) 한국어 기기로 둔다.
// 영어로 시작하는 경우는 tests/i18n.test.tsx 가 따로 본다
Object.defineProperty(window.navigator, 'language', { value: 'ko-KR', configurable: true })

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  resetI18n()
})
Object.defineProperty(window, 'matchMedia', {
  value: (q: string) => ({ matches: q.includes('reduce'), media: q, addEventListener() {}, removeEventListener() {} }),
})
Element.prototype.scrollTo = function () {}
