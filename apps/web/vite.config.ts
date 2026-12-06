/// <reference types="vitest" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import basicSsl from '@vitejs/plugin-basic-ssl'
import { VitePWA } from 'vite-plugin-pwa'

// VITE_HTTPS=1 이면 자체 서명 HTTPS로 띄운다 → http://<서버IP>에서 막히는 마이크(Web Speech)를 폰·PC에서 시험할 때
const https = process.env.VITE_HTTPS === '1'
const vitest = !!process.env.VITEST

// PWA: 설치·홈 화면 아이콘 + 앱 껍데기 캐시. /api 는 절대 캐시하지 않는다 (NetworkOnly).
// 개발 서버(devOptions)에서는 서비스 워커를 켜지 않는다 — HMR과 섞이지 않게.
// 매니페스트는 여기 한 곳에서만 만든다(바로가기 포함). 알림 액션 처리(public/sw-notify.js)는 Workbox 워커가 불러온다
// — 예전에는 public/sw.js·manifest.webmanifest 를 따로 두어 운영 빌드에서 이 플러그인의 산출물과 이름이 겹쳤다 (ADR-015).
const pwa = VitePWA({
  registerType: 'autoUpdate',
  includeAssets: ['icon.svg', 'apple-touch-icon.png'],
  manifest: {
    name: '알쓸말 — 서류 읽기·기한 알림',
    short_name: '알쓸말',
    description: '받은 임대차·세무·노무 서류의 위험과 기한을 원문 근거와 함께 알려 주는 서비스',
    // 바로가기 (Todoist 트레이 메뉴·퀵애드의 자리): 서류 넣기 · 기한 · 용어 찾기 — lib/desktop.ts consumeUrlIntents
    shortcuts: [
      { name: '서류 넣기', short_name: '서류 넣기', url: '/?go=doc-new', icons: [{ src: '/icon-192.png', sizes: '192x192' }] },
      { name: '처리할 기한 보기', short_name: '기한', url: '/?go=deadlines', icons: [{ src: '/icon-192.png', sizes: '192x192' }] },
      { name: '모르는 말 찾기', short_name: '용어 찾기', url: '/?go=terms', icons: [{ src: '/icon-192.png', sizes: '192x192' }] }, // 용어 탭(서류 용어, ADR-016) — 예전에는 조직 말 찾기(?go=lookup)
    ],
    lang: 'ko',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    theme_color: '#F7F5EF',
    background_color: '#F7F5EF',
    icons: [
      { src: '/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
      { src: '/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
      { src: '/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
      { src: '/icon.svg', sizes: 'any', type: 'image/svg+xml', purpose: 'any' },
    ],
  },
  workbox: {
    importScripts: ['sw-notify.js'], // 알림 액션(notificationclick) 처리
    navigateFallback: '/index.html',
    navigateFallbackDenylist: [/^\/api\//],
    runtimeCaching: [{ urlPattern: ({ url }) => url.pathname.startsWith('/api/'), handler: 'NetworkOnly' }],
  },
  devOptions: { enabled: false },
})

// 브라우저는 5173 하나만 안다. /api 는 같은 컨테이너의 FastAPI(8000)로 프록시 (CORS 불필요)
export default defineConfig({
  plugins: [react(), ...(https ? [basicSsl()] : []), ...(vitest ? [] : [pwa])],
  // xfwd: X-Forwarded-For로 실제 클라이언트 IP를 넘긴다 (비회원 체험의 IP별 한도가 모두 127.0.0.1로 묶이지 않게)
  server: { host: true, port: 5173, proxy: { '/api': { target: 'http://localhost:8000', xfwd: true } } },
  preview: { host: true, port: 5173, proxy: { '/api': { target: 'http://localhost:8000', xfwd: true } } },
  test: { environment: 'jsdom', setupFiles: ['./tests/setup.ts'], include: ['tests/**/*.test.{ts,tsx}'], css: false },
})
