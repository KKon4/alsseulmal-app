import { QueryClientProvider } from '@tanstack/react-query'
import { useEffect, useLayoutEffect } from 'react'
import { AppShell } from './components/AppShell'
import { PhoneShell } from './components/PhoneShell'
import { queryClient } from './queryClient'
import { AdminVerify } from './screens/AdminVerify'
import { Answer } from './screens/Answer'
import { Ask } from './screens/Ask'
import { Context } from './screens/Context'
import { Deadlines } from './screens/Deadlines'
import { DocNew } from './screens/DocNew'
import { Docs } from './screens/Docs'
import { DocView } from './screens/DocView'
import { Dictionary } from './screens/Dictionary'
import { Forgot } from './screens/Forgot'
import { Inbox } from './screens/Inbox'
import { Learn } from './screens/Learn'
import { Login } from './screens/Login'
import { Lookup } from './screens/Lookup'
import { MyPage } from './screens/MyPage'
import { OAuthCallback } from './screens/OAuthCallback'
import { Onboarding1 } from './screens/Onboarding1'
import { Onboarding2 } from './screens/Onboarding2'
import { Quiz } from './screens/Quiz'
import { Reset } from './screens/Reset'
import { Settings } from './screens/Settings'
import { Signup } from './screens/Signup'
import { Splash } from './screens/Splash'
import { Start } from './screens/Start'
import { Terms } from './screens/Terms'
import { Translate } from './screens/Translate'
import { Verify } from './screens/Verify'
import { boot } from './lib/boot'
import { startI18n } from './lib/i18n'
import { DEMO_MODE } from './lib/layout'
import { useStore, type Screen } from './store'

// 화면별 탭·내비게이션 여부, 자막은 데모 무대(?demo=1)에서만 (프로토타입 HTML의 data-tab / data-caption)
const DICT_CAPTION = '⑥ 신조어는 AI 먼저, 사람이 검증'
const META: Record<Screen, { tab: string; caption: string; tabbar: boolean }> = {
  splash: { tab: '', caption: '', tabbar: false },
  // 11주차 피벗(ADR-015·016): 핵심 제품 = 문서 읽기. 탭은 문서 · 기한 · 용어(서류 용어) · 설정
  start: { tab: '', caption: '① 어떤 서류를 읽을지 고릅니다 — 집 계약 서류 · 일·사업 서류', tabbar: false },
  docs: { tab: 'docs', caption: '② 서류 넣기 → 확인할 곳과 기한', tabbar: true },
  'doc-new': { tab: 'docs', caption: '② 사진 · PDF·워드·한글 파일 · 붙여넣기 · 말로', tabbar: true },
  doc: { tab: 'docs', caption: '③ 확인할 곳 → 쉬운 설명 + 원문 대조', tabbar: true },
  deadlines: { tab: 'deadlines', caption: '④ 기한 카드 — 날짜의 출처와 확신도', tabbar: true },
  terms: { tab: 'terms', caption: '⑤ 용어 — 넣은 서류에 나온 어려운 말을 쉬운 말로', tabbar: true },
  'onboarding-1': { tab: '', caption: '① 새로 합류한 조직을 고릅니다', tabbar: false },
  'onboarding-2': { tab: '', caption: '① 이전 조직·세대는 비교용 (선택)', tabbar: false },
  login: { tab: '', caption: '로그인 없이도 서류 점검 체험', tabbar: false },
  signup: { tab: '', caption: '가입하면 서류·기한 카드 저장, 알림까지', tabbar: false },
  forgot: { tab: '', caption: '', tabbar: false },
  reset: { tab: '', caption: '', tabbar: false },
  verify: { tab: '', caption: '', tabbar: false },
  oauth: { tab: '', caption: '', tabbar: false },
  lookup: { tab: 'terms', caption: '② 모르는 말 → 우리 조직의 뜻 + 다른 데서는', tabbar: true },
  translate: { tab: 'terms', caption: '② 음성·녹음·타이핑 어떤 입력도 OK', tabbar: true },
  context: { tab: 'terms', caption: '④ 같은 말, 다른 뜻을 알려줍니다', tabbar: true },
  learn: { tab: 'terms', caption: '⑤ 카드로 익힙니다', tabbar: true },
  dictionary: { tab: 'terms', caption: DICT_CAPTION, tabbar: true },
  'community-ask': { tab: 'terms', caption: DICT_CAPTION, tabbar: true },
  'community-answer': { tab: 'terms', caption: DICT_CAPTION, tabbar: true },
  inbox: { tab: 'terms', caption: DICT_CAPTION, tabbar: true },
  mypage: { tab: '', caption: '내 정보와 알림', tabbar: true },
  quiz: { tab: '', caption: '퀴즈로 집단 네이티브 인증', tabbar: true },
  settings: { tab: 'settings', caption: '', tabbar: true },
  'admin-verify': { tab: '', caption: DICT_CAPTION, tabbar: true },
}

function ScreenView({ screen }: { screen: Screen }) {
  switch (screen) {
    case 'splash':
      return <Splash />
    case 'start':
      return <Start />
    case 'docs':
      return <Docs />
    case 'doc-new':
      return <DocNew />
    case 'doc':
      return <DocView />
    case 'deadlines':
      return <Deadlines />
    case 'terms':
      return <Terms />
    case 'onboarding-1':
      return <Onboarding1 />
    case 'onboarding-2':
      return <Onboarding2 />
    case 'login':
      return <Login />
    case 'signup':
      return <Signup />
    case 'forgot':
      return <Forgot />
    case 'reset':
      return <Reset />
    case 'verify':
      return <Verify />
    case 'oauth':
      return <OAuthCallback />
    case 'lookup':
      return <Lookup />
    case 'translate':
      return <Translate />
    case 'context':
      return <Context />
    case 'learn':
      return <Learn />
    case 'dictionary':
      return <Dictionary />
    case 'community-ask':
      return <Ask />
    case 'community-answer':
      return <Answer />
    case 'inbox':
      return <Inbox />
    case 'mypage':
      return <MyPage />
    case 'quiz':
      return <Quiz />
    case 'settings':
      return <Settings />
    case 'admin-verify':
      return <AdminVerify />
  }
}

function Shell() {
  const screen = useStore((s) => s.screen)
  const setCaption = useStore((s) => s.setCaption)
  useEffect(() => {
    boot()
  }, [])
  // 그려진 한국어를 고른 언어로 — 첫 화면도 칠하기 전에 (lib/i18n)
  useLayoutEffect(() => {
    startI18n()
  }, [])
  useEffect(() => {
    if (DEMO_MODE) setCaption(META[screen].caption)
  }, [screen, setCaption])
  const m = META[screen]
  const view = <ScreenView key={screen} screen={screen} />
  if (DEMO_MODE)
    return (
      <PhoneShell tab={m.tab} showTabs={m.tabbar}>
        {view}
      </PhoneShell>
    )
  return (
    <AppShell screen={screen} tab={m.tab} nav={m.tabbar}>
      {view}
    </AppShell>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <Shell />
    </QueryClientProvider>
  )
}
