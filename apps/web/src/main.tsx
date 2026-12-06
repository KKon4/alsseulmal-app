import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { DEMO_MODE } from './lib/layout'
import { useStore } from './store'
import { queryClient } from './queryClient'
import { clearI18nLog, i18nMisses, i18nSeen } from './lib/i18n'
import './styles/tokens.css'
import './styles/app.css'

// 개발 서버에서만: 브라우저 스모크 테스트가 상태를 조정할 수 있게
// __alssI18n: 영어 화면에서 사전에 없어 한국어로 남은 말 · 옮긴 말 (e2e/sweep.mjs 의 영어 훑기가 본다)
if (import.meta.env.DEV)
  Object.assign(window as unknown as Record<string, unknown>, { __alss: useStore, __alssQuery: queryClient, __alssI18n: { misses: i18nMisses, seen: i18nSeen, clear: clearI18nLog } })

// 데모 무대(폰 프레임)는 프로토타입 CSS의 body 여백을 그대로 쓴다
if (DEMO_MODE) document.body.classList.add('demo')

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
