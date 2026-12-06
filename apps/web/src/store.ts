// Zustand 스토어 = 클라이언트 상태 (화면, 세션 토큰, 번역 초안·입력 방식, 로그인 전 온보딩 선택).
// 서버 상태(카드·사전·내 정보·알림·커뮤니티)는 TanStack Query (queryClient.ts).
import { create } from 'zustand'
import { api, ApiFail, configureClient, errFull, errMessage, type ApiError, type ContextResult, type DocLang, type DocLevel, type DocOut, type DocSource, type Group, type MeOut, type Segment, type SourceRef, type Tokens, type TranslateResult } from './api/client'
import { pollJob } from './api/jobs'
import { translateStream } from './api/sse'
import { loadTokens, saveTokens, type StoredTokens } from './lib/auth'
import { idsOf, NO_FOREIGN, pickFromServer, srcGroups, targetFromServer, tgtGroups, type Pick, type TargetPick } from './lib/labels'
import { clearQuotes, mergeQuotes, rememberQuotes } from './lib/docCache'
import { clearChecks } from './lib/docChecks'
import { resetTr } from './lib/quoteTr'
import { setI18nLang } from './lib/i18n'
import { o1On } from './lib/features'
import { load, save } from './lib/storage'
import { timing } from './lib/timing'
import { uuid4 } from './lib/uuid'
import { qk, queryClient } from './queryClient'

export type Screen =
  | 'splash'
  | 'start'
  | 'docs'
  | 'doc-new'
  | 'doc'
  | 'deadlines'
  | 'terms'
  | 'onboarding-1'
  | 'onboarding-2'
  | 'login'
  | 'signup'
  | 'forgot'
  | 'reset'
  | 'verify'
  | 'oauth'
  | 'lookup'
  | 'translate'
  | 'context'
  | 'learn'
  | 'dictionary'
  | 'community-ask'
  | 'community-answer'
  | 'inbox'
  | 'mypage'
  | 'quiz'
  | 'settings'
  | 'admin-verify'
export type Mode = 'voice' | 'file' | 'type'

/** 로그인해야 쓸 수 있는 화면 (비회원은 서류 점검 체험·말 찾기만) */
export const AUTH_SCREENS: Screen[] = ['deadlines', 'context', 'learn', 'dictionary', 'community-ask', 'community-answer', 'inbox', 'mypage', 'quiz', 'admin-verify']
export const LOGIN_NOTICE = '로그인하면 기한 카드를 저장하고 알림을 받을 수 있어요'
/** 옵션 모듈 O1(용어) 화면에서의 로그인 안내 */
export const TERMS_NOTICE = '로그인하면 카드 저장·퀴즈 복습을 쓸 수 있어요'
/** 옵션 모듈 O1(조직 말 학습)의 화면 — 조직을 고른 뒤에 쓴다 (ADR-015) */
export const TERMS_SCREENS: Screen[] = ['lookup', 'translate', 'context', 'learn', 'dictionary', 'community-ask', 'community-answer', 'inbox', 'quiz']
/** 기능 스위치 `o1` 이 꺼진 빌드에서는 어떤 길로도 갈 수 없는 화면 — 조직·세대 고르기, 조직 말 학습, 커뮤니티 (ADR-016) */
export const O1_SCREENS: Screen[] = ['onboarding-1', 'onboarding-2', ...TERMS_SCREENS, 'admin-verify']
/** note = 파일을 어떻게 읽었는지 한 줄 (글자가 정확한 파일을 고르는 즉시 점검할 때 결과 화면에 보여 준다) */
export type DocInput = { text: string; source: DocSource; sample?: string | null; docType?: string | null; note?: string }
export type DocDraft = { text: string; source: DocSource; sample: string | null; auto: boolean }
const EMPTY_DRAFT: DocDraft = { text: '', source: 'paste', sample: null, auto: false }
/** 문서 화면의 '넣는 방법' 버튼을 누른 채로 서류 넣기 화면에 들어올 때 이어서 할 일 (화면이 열리면 한 번 쓰고 비운다) */
export type DocIntent = { kind: 'file'; file: File; source: DocSource } | { kind: 'paste'; text: Promise<string> } | { kind: 'voice' }

export const SAMPLE_TEXT = '폼 미쳤다 ㅋㅋ 오늘 완전 찢었음'
export const SAMPLE_CONTEXT = '검토해 보겠습니다.'
export const SAMPLE_ASK = "'럭키비키'가 뭐예요? 팀 단톡에서 나왔어요"

// 맥락 해설 칩 프리셋 (탭할 때마다 다음 값)
export const CHIP_PRESETS = {
  relation: ['팀장→팀원', '동료', '고객'],
  situation: ['예산 요청', '일정', '피드백'],
  mood: ['신중', '가벼움', '급함'],
} as const
export type ChipKind = keyof typeof CHIP_PRESETS
export type ChipPick = Partial<Record<ChipKind, string>>

/** 스트리밍 중인 번역 결과: 토큰이 오는 대로 phrase가 늘고, done 이벤트에서 확정 */
export type TrView = Partial<TranslateResult> & { id: string; phrase: string; sources: SourceRef[]; done: boolean }

type Session = {
  deviceId: string
  me: Pick
  you: TargetPick
  onboarded: boolean
  inputMode: Mode
  /** 수위 높은 표현(욕설·성적 표현·멸칭) 예문 가리기 — 기기 설정, 기본 켬 */
  hideExplicit: boolean
  // ---------- 11주차 피벗 (ADR-015) ----------
  /** 세그먼트: A 임차인 · B 사업주 ('' = 아직 안 고름) */
  segment: Segment
  /** 문서 설명 언어·수준 */
  docLang: DocLang
  docLevel: DocLevel
  /** 시작 화면(세그먼트·언어)을 마쳤다 */
  started: boolean
  /** 옵션 모듈 O1(조직 말 학습) 켬 — 기능 스위치 `o1` 이 켜진 빌드에서만 뜻이 있다 (lib/features.ts 의 o1On) */
  o1: boolean
}
const SESSION_KEY = 'alss-session'
const RECENT_KEY = 'alss-recent-lookups'
export const DEFAULT_ME: Pick = { gen: 'gen20', orgs: ['org_new'] }
// ADR-011: '이전 조직·세대'는 비교용·선택 — 세대만 기본값, 조직은 비움
export const DEFAULT_YOU: TargetPick = { gen: 'gen50', orgs: [], lang: NO_FOREIGN }
const DEFAULT_SESSION: Session = {
  deviceId: '',
  me: DEFAULT_ME,
  you: DEFAULT_YOU,
  onboarded: false,
  inputMode: 'type',
  hideExplicit: true,
  segment: '',
  docLang: 'ko',
  docLevel: 'easy',
  started: false,
  o1: true,
}
const DOC_LANGS: DocLang[] = ['ko', 'en', 'zh', 'vi', 'ja']
/**
 * 설명 언어의 기본값은 기기의 언어를 따른다 — 한국어가 아닌 기기에서 한국어로 시작하지 않는다
 * (유저테스트 2026-11-28, R5: 첫 화면부터 한국어라 외국인이 헷갈린다). 고른 뒤에는 고른 값을 쓴다.
 */
export function deviceDocLang(): DocLang {
  const l = (typeof navigator !== 'undefined' && navigator.language ? navigator.language : 'ko').toLowerCase()
  const hit = DOC_LANGS.find((code) => l.startsWith(code))
  return hit ?? 'en'
}

function loadSession(): Session {
  const raw = load<Partial<Session> & Record<string, unknown>>(SESSION_KEY, {})
  const s: Session = {
    deviceId: typeof raw.deviceId === 'string' ? raw.deviceId : '',
    me: raw.me ?? DEFAULT_SESSION.me,
    you: raw.you ?? DEFAULT_SESSION.you,
    onboarded: !!raw.onboarded,
    inputMode: raw.inputMode ?? 'type',
    hideExplicit: raw.hideExplicit !== false,
    segment: raw.segment === 'A' || raw.segment === 'B' ? raw.segment : '',
    docLang: DOC_LANGS.includes(raw.docLang as DocLang) ? (raw.docLang as DocLang) : deviceDocLang(),
    docLevel: raw.docLevel === 'detail' ? 'detail' : 'easy',
    started: !!raw.started,
    o1: raw.o1 !== false,
  }
  if (!s.deviceId || !/^[A-Za-z0-9-]{8,64}$/.test(s.deviceId)) s.deviceId = uuid4()
  save(SESSION_KEY, s)
  return s
}

/** 데모가 끝나면 되돌릴 세션 스냅샷 */
export type SessionSnapshot = {
  tokens: StoredTokens | null
  remember: boolean
  me: Pick
  you: TargetPick
  onboarded: boolean
  inputMode: Mode
  hideExplicit: boolean
  segment: Segment
  docLang: DocLang
  docLevel: DocLevel
  started: boolean
}

export type State = Session & {
  // ---------- 인증 ----------
  tokens: StoredTokens | null
  remember: boolean
  setAuth: (tokens: Tokens, remember?: boolean) => void
  /** 로그인·가입·재설정 직후: 내 정보 반영 + 집단 동기화 */
  afterAuth: (user: MeOut, opts?: { isNew?: boolean }) => Promise<void>
  bootSession: () => Promise<void>
  logout: () => Promise<void>
  handleLoggedOut: () => void
  loginNotice: string | null
  afterLogin: Screen | null
  requireLogin: (target?: Screen, notice?: string) => void
  finishLogin: () => void
  loginSheet: string | null
  openLoginSheet: (msg: string) => void
  closeLoginSheet: () => void
  deepToken: string
  /** 소셜 로그인 콜백 (/oauth/{p}?code&state) */
  deepOAuth: DeepOAuth | null
  snapshot: () => SessionSnapshot
  restore: (s: SessionSnapshot) => Promise<void>

  // ---------- 집단 ----------
  groups: Group[]
  groupsError: string | null
  loadGroups: () => Promise<void>
  setMe: (me: Pick) => void
  setYou: (you: TargetPick) => void
  finishOnboarding: () => void
  syncGroups: () => Promise<void>
  setInputMode: (m: Mode) => void

  // ---------- 문서 읽기 (ADR-015) ----------
  setSegment: (s: Segment) => void
  setDocPrefs: (p: { lang?: DocLang; level?: DocLevel }) => void
  setO1: (v: boolean) => void
  finishStart: () => void
  /** 세그먼트·설명 언어·수준을 서버에 올린다 (로그인했을 때만) */
  syncDocSettings: () => Promise<void>
  /** 서류 넣기 화면에 미리 채울 글 (팔레트 붙여넣기·샘플). auto=true 면 열리자마자 점검 */
  docDraft: DocDraft
  docIntent: DocIntent | null
  openDocNew: (from: string, draft?: Partial<DocDraft>, intent?: DocIntent) => void
  /** 지금 보고 있는 점검 결과와 그 원문 — 원문은 메모리에만 둔다 */
  doc: DocOut | null
  docText: string
  /** 지금 보는 서류를 어떻게 읽었는지 한 줄 (이 기기에만 · 다시 열면 없다) */
  docNote: string
  docBusy: boolean
  docError: string | null
  /** AI 쉬운 설명 단계 (규칙 결과를 먼저 보여 주고 뒤에 합친다) */
  docAi: 'idle' | 'loading' | 'done' | 'failed'
  runAnalyze: (input: DocInput, opts?: { stay?: boolean }) => Promise<boolean>
  openDoc: (id: number) => Promise<void>
  /** 비회원이 점검한 서류 — 로그인 직후 저장한다 (메모리에만) */
  pendingDoc: DocInput | null
  /** 기한 화면에서 펼쳐 보일 카드 (알림의 '지금 확인') */
  focusDeadline: number | null
  openDeadline: (id: number | null) => void
  /** 용어 탭(서류 용어, ADR-016)의 찾기 글 */
  termQuery: string
  setTermQuery: (q: string) => void
  /** 점검 결과의 원문 전체에서 자리를 표시할 용어 (용어 시트의 '원문에서 보기') */
  termFocus: string | null
  setTermFocus: (code: string | null) => void
  /** 그 서류를 열어 원문에서 그 말이 나온 자리를 보여 준다 */
  showTermInDoc: (docId: number | null, code: string) => Promise<void>
  /** 옵션 모듈 O1(조직 말 학습) 화면으로 — 조직을 아직 안 골랐으면 먼저 고른다. O1 이 닫혀 있으면 용어 탭(서류 용어)으로 */
  openTerms: (target?: Screen) => void
  afterOnboarding: Screen | null

  // ---------- 화면 ----------
  screen: Screen
  go: (s: Screen) => void
  caption: string
  setCaption: (c: string) => void
  toast: { msg: string; n: number }
  showToast: (msg: string) => void

  // ---------- 번역 ----------
  text: string
  setText: (t: string) => void
  translating: boolean
  result: TrView | null
  resultNotice: ApiError | null
  translateError: string | null
  lastInputMode: Mode
  /** 번역에 같이 보내는 상황 칩 (관계·상황·분위기, 선택) — 프롬프트에만 쓰이고 저장되지 않는다 (ADR-008) */
  trChips: ChipPick
  cycleTrChip: (kind: ChipKind) => void
  runTranslate: (mode?: Mode) => Promise<void>
  cancelTranslate: () => void
  saving: boolean
  savedIds: string[]
  /** 비회원이 저장을 눌렀던 번역 — 로그인·가입 직후 자동 저장 */
  pendingSave: string | null
  saveTranslation: (id: string) => Promise<boolean>
  saveResult: () => Promise<boolean>
  clearResult: () => void

  // ---------- 해설 ----------
  contextText: string
  contextFrom: 'sample' | 'translate'
  contextTrId: string | null
  context: ContextResult | null
  contextNotice: ApiError | null
  contextFor: string
  contextLoading: boolean
  contextError: string | null
  chips: ChipPick
  recLoading: boolean
  recError: string | null
  openContext: (text?: string, trId?: string) => void
  loadContext: () => Promise<void>
  cycleChip: (kind: ChipKind) => Promise<void>

  // ---------- 학습 ----------
  cardIdx: number
  setCardIdx: (i: number) => void

  // ---------- 찾기 (ADR-011) ----------
  lookupQuery: string
  setLookupQuery: (q: string) => void
  /** 마지막으로 '찾기'를 누른 말 (빈 문자열이면 안내 화면) */
  lookupSubmitted: string
  submitLookup: (q: string) => void
  recentLookups: string[]
  setHideExplicit: (v: boolean) => void
  /** 사전 화면이 열릴 때 쓸 집단 필터 (null = 우리 조직 기본값). 찾기 → '사전에서 보기'는 ''(전체)로 연다 */
  dictGroup: string | null
  setDictGroup: (g: string | null) => void

  // ---------- 커뮤니티 ----------
  askDraft: string
  setAskDraft: (t: string) => void
  askTarget: string
  setAskTarget: (code: string) => void
  questionId: number | null
  openQuestion: (id: number) => void
  quizGroup: string
  openQuiz: (group: string) => void
  dictQuery: string
  setDictQuery: (q: string) => void

  // ---------- 데모 ----------
  autoplay: boolean
  setAutoplay: (v: boolean) => void
  resetDemoState: () => void
}

function persist(s: State) {
  const { deviceId, me, you, onboarded, inputMode, hideExplicit, segment, docLang, docLevel, started, o1 } = s
  save(SESSION_KEY, { deviceId, me, you, onboarded, inputMode, hideExplicit, segment, docLang, docLevel, started, o1 })
}

/** 로그인·딥링크 뒤에 돌아갈 첫 화면 */
export const homeScreen = (s: { started: boolean }): Screen => (s.started ? 'docs' : 'start')

export type DeepOAuth = { provider: 'kakao' | 'google'; code: string; state: string; error: string }

/** 딥 링크: /verify?token= · /reset?token= · /admin/verify · /oauth/{kakao|google}?code&state (라우터 라이브러리 없이 첫 화면만 정한다) */
export function screenFromLocation(loc: { pathname: string; search: string } = window.location): {
  screen: Screen | null
  token: string
  oauth: DeepOAuth | null
} {
  const q = new URLSearchParams(loc.search)
  const token = q.get('token') ?? ''
  const p = loc.pathname.replace(/\/+$/, '')
  if (p === '/verify' && token) return { screen: 'verify', token, oauth: null }
  if (p === '/reset' && token) return { screen: 'reset', token, oauth: null }
  if (p === '/admin/verify') return { screen: 'admin-verify', token: '', oauth: null }
  const m = /^\/oauth\/(kakao|google)$/.exec(p)
  if (m)
    return {
      screen: 'oauth',
      token: '',
      oauth: { provider: m[1] as DeepOAuth['provider'], code: q.get('code') ?? '', state: q.get('state') ?? '', error: q.get('error') ?? '' },
    }
  return { screen: null, token: '', oauth: null }
}

function cleanUrl(screen: Screen) {
  try {
    const want = screen === 'admin-verify' ? '/admin/verify' : '/'
    if (window.location.pathname !== want || (want === '/' && window.location.search)) window.history.replaceState(null, '', want)
  } catch {
    /* 테스트 환경 등 */
  }
}

let trCtrl: AbortController | null = null
let recSeq = 0
let docSeq = 0
const initialAuth = loadTokens()
const initialSession = loadSession()

export const useStore = create<State>()((set, get) => ({
  ...initialSession,

  // ---------- 인증 ----------
  tokens: initialAuth.tokens,
  remember: initialAuth.remember,
  setAuth: (t, remember) => {
    const r = remember ?? get().remember
    const tokens = { access: t.access_token, refresh: t.refresh_token }
    saveTokens(tokens, r)
    set({ tokens, remember: r })
  },
  afterAuth: async (user, opts) => {
    queryClient.setQueryData(qk.me, user)
    // 체험 중 저장을 눌렀던 번역은 (서버가 체험 번역을 계정으로 옮겼으니) 바로 저장
    const pending = get().pendingSave
    if (pending) {
      set({ pendingSave: null })
      void get().saveTranslation(pending)
    }
    const s = get()
    if (opts?.isNew || !user.my?.gen) {
      // 새 계정(또는 서버에 집단이 없음): 로그인 전에 고른 집단을 올린다
      if (s.onboarded) await s.syncGroups()
    } else {
      set({ me: pickFromServer(user.my, s.me), you: targetFromServer(user.target, s.you), onboarded: true })
      persist(get())
    }
    // 세그먼트·설명 언어(ADR-015): 서버에 있으면 그것을 따르고, 없으면 이 기기에서 고른 것을 올린다
    if (user.segment === 'A' || user.segment === 'B') {
      set({ segment: user.segment, docLang: (user.doc_lang as DocLang) ?? 'ko', docLevel: user.doc_level ?? 'easy', started: true })
      persist(get())
    } else if (get().segment) {
      await get().syncDocSettings()
    }
    // 체험으로 점검한 서류는 로그인 직후 저장한다 (기한 카드·알림을 쓰려면 서버에 있어야 한다)
    const pendingDoc = get().pendingDoc
    if (pendingDoc) {
      set({ pendingDoc: null })
      void get()
        .runAnalyze(pendingDoc, { stay: true })
        .then((ok) => ok && get().showToast('기한 카드에 저장했어요'))
    }
  },
  bootSession: async () => {
    if (!get().tokens) return
    try {
      const user = await queryClient.fetchQuery({ queryKey: qk.me, queryFn: api.me })
      await get().afterAuth(user)
    } catch {
      /* 401이면 handleLoggedOut이 처리 */
    }
  },
  logout: async () => {
    if (get().tokens) await api.logout().catch(() => undefined)
    saveTokens(null, get().remember)
    trCtrl?.abort()
    queryClient.clear()
    docSeq++
    clearQuotes() // 이 기기에 보관한 서류 발췌도 지운다 (여럿이 쓰는 기기 대비) — 발췌의 번역도 같은 곳에 있다
    resetTr() // 화면에 들고 있던 번역과 받는 중인 번역도 버린다
    clearChecks()
    set({ tokens: null, result: null, resultNotice: null, translateError: null, context: null, contextFor: '', savedIds: [], questionId: null, loginNotice: null, afterLogin: null, pendingSave: null, doc: null, docText: '', docNote: '', docBusy: false, docAi: 'idle', pendingDoc: null, focusDeadline: null })
    get().go('login')
  },
  handleLoggedOut: () => {
    if (!get().tokens) return
    saveTokens(null, get().remember)
    queryClient.clear()
    set({ tokens: null })
    get().showToast('다시 로그인해 주세요')
    const sc = get().screen
    if (AUTH_SCREENS.includes(sc)) get().requireLogin(sc, '로그인이 만료됐어요. 다시 로그인해 주세요')
  },
  loginNotice: null,
  afterLogin: null,
  requireLogin: (target, notice) => {
    // 조직 말 학습(옵션 모듈)의 안내 문구는 그 모듈이 열린 빌드에서만 쓴다 (ADR-016)
    const fallback = target && TERMS_SCREENS.includes(target) && o1On(get().o1) ? TERMS_NOTICE : LOGIN_NOTICE
    set({ loginNotice: notice ?? fallback, afterLogin: target ?? null, loginSheet: null })
    get().go('login')
  },
  finishLogin: () => {
    // 시작 화면(세그먼트)을 아직 안 거쳤으면 먼저 거기로
    const next = get().started ? (get().afterLogin ?? 'docs') : 'start'
    set({ loginNotice: null, afterLogin: null, loginSheet: null })
    get().go(next)
  },
  loginSheet: null,
  openLoginSheet: (msg) => set({ loginSheet: msg }),
  closeLoginSheet: () => set({ loginSheet: null }),
  deepToken: '',
  deepOAuth: null,
  snapshot: () => {
    const s = get()
    return {
      tokens: s.tokens,
      remember: s.remember,
      me: s.me,
      you: s.you,
      onboarded: s.onboarded,
      inputMode: s.inputMode,
      hideExplicit: s.hideExplicit,
      segment: s.segment,
      docLang: s.docLang,
      docLevel: s.docLevel,
      started: s.started,
    }
  },
  restore: async (snap) => {
    trCtrl?.abort()
    // 내 계정으로 데모를 돌렸다면 그사이 refresh로 바뀐 '지금' 토큰을 유지한다 (옛 토큰은 이미 폐기됐을 수 있음)
    const tokens = snap.tokens ? (get().tokens ?? snap.tokens) : null
    saveTokens(tokens, snap.remember)
    queryClient.clear()
    docSeq++ // 데모가 돌리던 점검의 뒤늦은 응답은 버린다
    set({
      tokens,
      remember: snap.remember,
      me: snap.me,
      you: snap.you,
      onboarded: snap.onboarded,
      inputMode: snap.inputMode,
      hideExplicit: snap.hideExplicit,
      segment: snap.segment,
      docLang: snap.docLang,
      docLevel: snap.docLevel,
      started: snap.started,
      savedIds: [],
      questionId: null,
      doc: null,
      docText: '',
      docNote: '',
      docBusy: false,
      docError: null,
      docAi: 'idle',
      pendingDoc: null,
      termQuery: '',
      termFocus: null,
      focusDeadline: null,
    })
    persist(get())
    // 내 계정이었다면 서버 쪽 설정(읽는 서류·설명 언어·수준)과 집단도 원래대로
    if (tokens) await get().syncDocSettings()
    if (tokens && snap.onboarded) await get().syncGroups()
  },

  // ---------- 집단 ----------
  groups: [],
  groupsError: null,
  loadGroups: async () => {
    try {
      const groups = await api.groups()
      set({ groups, groupsError: null })
    } catch (e) {
      set({ groupsError: errMessage(e) })
    }
  },
  setMe: (me) => {
    set({ me })
    persist(get())
  },
  setYou: (you) => {
    set({ you, context: null, contextFor: '' })
    persist(get())
  },
  finishOnboarding: () => {
    set({ onboarded: true })
    persist(get())
    get()
      .syncGroups()
      .catch(() => undefined)
  },
  syncGroups: async () => {
    const { tokens, me, you } = get()
    if (!tokens) return // 로그인 전: 스토어에만 두고 로그인 때 올린다
    try {
      const user = await api.putGroups({
        my: { gen: me.gen, orgs: me.orgs },
        target: { gen: you.gen || null, orgs: you.orgs, lang: you.lang !== NO_FOREIGN ? you.lang : null },
      })
      queryClient.setQueryData(qk.me, user)
      // 조직이 바뀌면 학습 홈·오늘의 카드·사전이 달라진다 — 조직을 올리기 전에 받아 둔 응답을 버린다
      void queryClient.invalidateQueries({ queryKey: qk.learnHome })
      void queryClient.invalidateQueries({ queryKey: qk.today })
      void queryClient.invalidateQueries({ queryKey: ['dict'] })
    } catch (e) {
      get().showToast(errMessage(e))
    }
  },
  setInputMode: (m) => {
    set({ inputMode: m })
    persist(get())
  },

  // ---------- 문서 읽기 (ADR-015) ----------
  setSegment: (segment) => {
    set({ segment })
    persist(get())
    queryClient.invalidateQueries({ queryKey: qk.deadlines }).catch(() => undefined)
  },
  setDocPrefs: (p) => {
    set({ docLang: p.lang ?? get().docLang, docLevel: p.level ?? get().docLevel })
    persist(get())
  },
  setO1: (o1) => {
    set({ o1 })
    persist(get())
  },
  finishStart: () => {
    set({ started: true })
    persist(get())
    get()
      .syncDocSettings()
      .catch(() => undefined)
  },
  syncDocSettings: async () => {
    const { tokens, segment, docLang, docLevel } = get()
    if (!tokens || !segment) return
    try {
      const user = await api.patchSettings({ segment, doc_lang: docLang, doc_level: docLevel })
      queryClient.setQueryData(qk.me, user)
      await queryClient.invalidateQueries({ queryKey: qk.deadlines })
    } catch (e) {
      get().showToast(errMessage(e))
    }
  },
  docDraft: EMPTY_DRAFT,
  docIntent: null,
  openDocNew: (from, draft, intent) => {
    set({ docDraft: { ...EMPTY_DRAFT, ...draft }, docError: null, docIntent: intent ?? null })
    void api.event('doc_add_open', { from }).catch(() => undefined)
    get().go('doc-new')
  },
  doc: null,
  docText: '',
  docNote: '',
  docBusy: false,
  docError: null,
  docAi: 'idle',
  pendingDoc: null,
  runAnalyze: async (input, opts) => {
    const text = input.text.trim()
    if (!text) {
      get().showToast('서류 내용을 먼저 넣어 주세요')
      return false
    }
    const seq = ++docSeq
    const { docLang, docLevel, segment, tokens } = get()
    const body = { text, source: input.source, sample: input.sample ?? null, doc_type: input.docType ?? null, lang: docLang, level: docLevel, segment: segment || null, llm: false }
    const refresh = () => {
      if (!get().tokens) return
      void queryClient.invalidateQueries({ queryKey: qk.deadlines })
      void queryClient.invalidateQueries({ queryKey: qk.docs })
      void queryClient.invalidateQueries({ queryKey: qk.docTerms })
    }
    if (!opts?.stay) set({ docBusy: true, docError: null, docAi: 'idle', loginSheet: null })
    try {
      // 1단계: 규칙 결과 (LLM 0회, 바로 온다)
      const d = await api.docAnalyze(body)
      if (seq !== docSeq) return false
      rememberQuotes(d)
      if (!opts?.stay) {
        set({ doc: d, docText: d.text ?? text, docNote: input.note ?? '', docBusy: false, termFocus: null, pendingDoc: tokens ? null : { ...input, text } })
        get().go('doc')
      }
      refresh()
      // 2단계: AI 쉬운 설명·다국어·추가 발견 (느리다 — 뒤에 합친다)
      if (d.llm.available) {
        if (!opts?.stay) set({ docAi: 'loading' })
        try {
          const d2 = await api.docAnalyze({ ...body, llm: true, doc_id: d.id ?? null })
          if (seq !== docSeq) return true
          rememberQuotes(d2)
          if (!opts?.stay) set({ doc: d2, docAi: d2.llm.used ? 'done' : 'failed' })
          refresh()
          void queryClient.invalidateQueries({ queryKey: qk.docTerms })
        } catch {
          if (seq === docSeq && !opts?.stay) set({ docAi: 'failed' })
        }
      }
      return true
    } catch (e) {
      if (seq !== docSeq) return false
      if (e instanceof ApiFail && e.code === 'TRIAL_EXHAUSTED') set({ docBusy: false, loginSheet: e.error.message })
      else if (!opts?.stay) set({ docBusy: false, docError: errFull(e) })
      else get().showToast(errMessage(e))
      return false
    }
  },
  openDoc: async (id) => {
    const seq = ++docSeq
    set({ docBusy: true, docError: null, docAi: 'idle' })
    try {
      const d = mergeQuotes(await api.doc(id))
      if (seq !== docSeq) return
      set({ doc: d, docText: d.text ?? '', docNote: '', docBusy: false, termFocus: null })
      get().go('doc')
    } catch (e) {
      if (seq === docSeq) {
        set({ docBusy: false })
        get().showToast(errMessage(e))
      }
    }
  },
  focusDeadline: null,
  openDeadline: (focusDeadline) => {
    set({ focusDeadline })
    if (get().tokens) get().go('deadlines')
    else get().requireLogin('deadlines')
  },
  afterOnboarding: null,
  termQuery: '',
  setTermQuery: (termQuery) => set({ termQuery }),
  termFocus: null,
  setTermFocus: (termFocus) => set({ termFocus }),
  showTermInDoc: async (docId, code) => {
    if (docId && get().doc?.id !== docId) await get().openDoc(docId)
    if (!get().doc) return
    set({ termFocus: code })
    get().go('doc')
  },
  openTerms: (target = 'lookup') => {
    const s = get()
    if (!o1On(s.o1)) {
      s.go('terms') // 조직 말 학습은 닫혀 있다 — 용어 탭은 서류 용어 (ADR-016)
      return
    }
    void api.event('o1_open', { screen: target }).catch(() => undefined)
    if (!s.onboarded) {
      // 조직 말 학습은 '우리 조직'을 고른 뒤에 — 온보딩을 마치면 가려던 화면으로
      set({ afterOnboarding: target })
      s.go('onboarding-1')
    } else if (!s.tokens && AUTH_SCREENS.includes(target)) s.requireLogin(target)
    else s.go(target)
  },

  // ---------- 화면 ----------
  // 스플래시는 처음 온 사람에게만 (시작 화면을 마친 사람은 바로 문서 화면)
  screen: initialSession.started ? 'docs' : 'splash',
  go: (target) => {
    // 조직 말 학습(옵션 모듈 O1)이 닫혀 있으면 그 화면으로는 가지 않는다 — 버튼·딥링크·알림·데모 어느 길이든 용어 탭(서류 용어)으로 (ADR-016)
    const screen: Screen = O1_SCREENS.includes(target) && !o1On(get().o1) ? 'terms' : target
    set({ screen })
    cleanUrl(screen)
  },
  caption: '',
  setCaption: (caption) => set({ caption }),
  toast: { msg: '', n: 0 },
  showToast: (msg) => set((s) => ({ toast: { msg, n: s.toast.n + 1 } })),

  // ---------- 번역 (SSE) ----------
  text: SAMPLE_TEXT,
  setText: (text) => set({ text }),
  trChips: {},
  cycleTrChip: (kind) =>
    set((st) => {
      // 미지정 → 프리셋 순서대로 → 다시 미지정
      const list: string[] = ['', ...CHIP_PRESETS[kind]]
      const i = list.indexOf(st.trChips[kind] ?? '')
      const next = list[(i + 1) % list.length]
      const trChips = { ...st.trChips }
      if (next) trChips[kind] = next
      else delete trChips[kind]
      return { trChips }
    }),
  translating: false,
  result: null,
  resultNotice: null,
  translateError: null,
  lastInputMode: 'type',
  runTranslate: async (mode) => {
    if (get().translating) return
    const t = get().text.trim()
    if (!t) {
      get().showToast('문장을 먼저 입력해 주세요')
      return
    }
    const input_mode = mode ?? get().inputMode
    // 체험 소진(TRIAL_EXHAUSTED)이면 직전 결과를 되살려 로그인 뒤 저장할 수 있게
    const prev = { result: get().result, resultNotice: get().resultNotice }
    trCtrl?.abort()
    const my = new AbortController()
    trCtrl = my
    set({ translating: true, result: null, resultNotice: null, translateError: null, lastInputMode: input_mode, loginSheet: null })
    const mine = () => trCtrl === my
    const empty: TrView = { id: '', phrase: '', sources: [], done: false }
    const patch = (p: Partial<TrView>) => mine() && set((s) => ({ result: { ...(s.result ?? empty), ...p } }))
    try {
      if (!get().groups.length) await get().loadGroups()
      const { groups, me, you } = get()
      if (!groups.length) throw new ApiFail(0, { code: 'NETWORK', message: get().groupsError ?? '집단 목록을 불러오지 못했어요' })
      await translateStream(
        {
          text: t,
          src_group_ids: idsOf(groups, srcGroups(me)),
          tgt_group_ids: idsOf(groups, tgtGroups(you)),
          input_mode,
          stream: true,
          ...Object.fromEntries(Object.entries(get().trChips).filter(([, v]) => !!v)), // 고른 칩만
        },
        {
          meta: (d) => patch({ id: d.id, sources: d.sources ?? [], phrase: '' }),
          // 첫 토큰부터 바로 그린다 (LOS-1)
          token: (d) => mine() && set((s) => ({ result: { ...(s.result ?? empty), phrase: (s.result?.phrase ?? '') + (d.text ?? '') } })),
          fields: (d) => patch({ meaning: d.meaning, mood: d.mood, register: d.register, foreign: d.foreign ?? {}, context_hint: d.context_hint }),
          done: (d) => {
            // done.phrase가 오면(빈 문자열이어도) 항상 확정 문장으로 교체 — 재생성·폴백·잘린 문장 방지
            const cur = get().result?.phrase ?? ''
            patch({
              confidence: d.confidence,
              gloss_regenerated: d.gloss_regenerated,
              answered_by: d.answered_by,
              phrase: typeof d.phrase === 'string' ? d.phrase : cur,
              done: true,
            })
            if (d.error && mine()) set({ resultNotice: d.error })
          },
          error: (e) => {
            // 중간에 끊긴 문장은 남기지 않는다 → 에러 상자 + 다시 시도
            if (mine()) set({ result: null, translateError: e.message || '번역에 실패했어요' })
          },
          json: (env) => {
            if (!mine()) return
            if (env.data) set({ result: { ...env.data, sources: env.data.sources ?? [], done: true }, resultNotice: env.error ?? null })
            else set({ translateError: env.error?.message ?? '결과가 없어요' })
          },
        },
        my.signal,
      )
      if (!mine()) return
      const r = get().result
      if (r && !r.done) set({ result: null, translateError: '응답이 중간에 끊겼어요. 다시 시도해 주세요' }) // done 없이 끝난 스트림
      else if (!r && !get().translateError) set({ translateError: '번역 결과를 받지 못했어요' })
    } catch (e) {
      if (!mine()) return
      if (e instanceof ApiFail && e.code === 'TRIAL_EXHAUSTED') {
        set({ result: prev.result?.done ? prev.result : null, resultNotice: prev.result?.done ? prev.resultNotice : null, loginSheet: e.error.message })
      } else if (e instanceof ApiFail && e.code === 'ABORTED') {
        /* 새 요청으로 대체됨 */
      } else {
        set({ result: null, translateError: errFull(e) })
      }
    } finally {
      if (mine()) {
        trCtrl = null
        set({ translating: false })
      }
    }
  },
  cancelTranslate: () => {
    trCtrl?.abort()
    trCtrl = null
    set({ translating: false })
  },
  saving: false,
  savedIds: [],
  pendingSave: null,
  saveTranslation: async (id) => {
    if (!get().tokens) {
      set({ pendingSave: id })
      get().requireLogin(get().screen)
      return false
    }
    if (get().saving) return false
    if (get().savedIds.includes(id)) {
      get().showToast('이미 학습 카드에 저장했어요')
      return true
    }
    set({ saving: true })
    try {
      const r = await api.save(id)
      set((s) => ({ savedIds: [...s.savedIds, id] }))
      // new_job=false: 이미 저장한 번역 — job_id는 기존 카드 생성 작업 (그래도 끝날 때까지 폴링)
      const fresh = r.new_job !== false
      get().showToast(fresh ? '학습 카드를 만드는 중이에요…' : '이미 저장한 번역이에요 · 카드 확인 중…')
      await pollJob(r.job_id, { intervalMs: timing.jobPollMs, timeoutMs: timing.jobTimeoutMs })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: qk.today }),
        queryClient.invalidateQueries({ queryKey: ['dict'] }),
        queryClient.invalidateQueries({ queryKey: qk.me }),
      ])
      get().showToast(fresh ? '학습 카드에 저장했어요' : '이미 학습 카드에 저장했어요')
      return true
    } catch (e) {
      set((s) => ({ savedIds: s.savedIds.filter((x) => x !== id) }))
      get().showToast(errMessage(e))
      return false
    } finally {
      set({ saving: false })
    }
  },
  saveResult: async () => {
    const r = get().result
    if (!r?.id || !r.done) return false
    return get().saveTranslation(r.id)
  },
  clearResult: () => {
    trCtrl?.abort()
    trCtrl = null
    set({ result: null, resultNotice: null, translateError: null, translating: false })
  },

  // ---------- 해설 ----------
  contextText: SAMPLE_CONTEXT,
  contextFrom: 'sample',
  contextTrId: null,
  context: null,
  contextNotice: null,
  contextFor: '',
  contextLoading: false,
  contextError: null,
  chips: {},
  recLoading: false,
  recError: null,
  openContext: (text, trId) => {
    if (text) set({ contextText: text, contextFrom: 'translate', contextTrId: trId ?? null })
    if (!get().tokens) {
      get().requireLogin('context')
      return
    }
    get().go('context')
  },
  loadContext: async () => {
    const { contextText, me, you, contextFor, groups, tokens } = get()
    if (!tokens) return
    const key = `${contextText}|${srcGroups(me)}|${tgtGroups(you)}`
    if (contextFor === key) return // 같은 문장은 이미 받았거나 받는 중
    set({ contextLoading: true, contextError: null, context: null, contextNotice: null, contextFor: key, chips: {}, recError: null })
    try {
      let gs = groups
      if (!gs.length) {
        await get().loadGroups()
        gs = get().groups
      }
      const r = await api.context({ text: contextText, src_group_ids: idsOf(gs, srcGroups(me)), tgt_group_ids: idsOf(gs, tgtGroups(you)) })
      if (get().contextFor !== key) return
      if (r.data) set({ context: r.data, contextNotice: r.error ?? null, contextLoading: false })
      else set({ contextError: r.error?.message ?? '해설을 받지 못했어요', contextFor: '', contextLoading: false })
    } catch (e) {
      if (get().contextFor === key) set({ contextError: errMessage(e), contextFor: '', contextLoading: false })
    }
  },
  cycleChip: async (kind) => {
    const { context, chips, contextText, me, you, groups, contextFor } = get()
    if (!context) return
    const list = CHIP_PRESETS[kind] as readonly string[]
    const cur = chips[kind] ?? context.chips[kind] ?? ''
    const i = list.indexOf(cur)
    const next: ChipPick = { ...chips, [kind]: list[(i + 1) % list.length] }
    // 서버가 정한 칩(미지정 제외)도 같이 보낸다
    for (const k of Object.keys(CHIP_PRESETS) as ChipKind[]) {
      const v = context.chips[k]
      if (!next[k] && v && v !== '미지정') next[k] = v
    }
    const seq = ++recSeq
    set({ chips: next, recLoading: true, recError: null })
    try {
      const r = await api.context({
        text: contextText,
        src_group_ids: idsOf(groups, srcGroups(me)),
        tgt_group_ids: idsOf(groups, tgtGroups(you)),
        relation: next.relation ?? null,
        situation: next.situation ?? null,
        mood: next.mood ?? null,
      })
      if (seq !== recSeq || get().contextFor !== contextFor) return
      const d = r.data
      // 칩을 바꾸면 추천 문장만 바뀐다 (비교 카드는 그대로)
      if (d) set((s) => ({ context: s.context ? { ...s.context, recommendation: d.recommendation, chips: d.chips ?? s.context.chips } : d }))
      else set({ recError: r.error?.message ?? '추천 문장을 받지 못했어요' })
    } catch (e) {
      if (seq === recSeq) set({ recError: errMessage(e) })
    } finally {
      if (seq === recSeq) set({ recLoading: false })
    }
  },

  // ---------- 학습 ----------
  cardIdx: 0,
  setCardIdx: (cardIdx) => set({ cardIdx }),

  // ---------- 찾기 (ADR-011) ----------
  lookupQuery: '',
  setLookupQuery: (lookupQuery) => set({ lookupQuery }),
  lookupSubmitted: '',
  recentLookups: load<string[]>(RECENT_KEY, []).filter((x) => typeof x === 'string'),
  submitLookup: (q) => {
    const t = q.trim().slice(0, 40)
    if (!t) return
    // 최근 찾은 말은 이 기기에만 (원문 미저장 원칙과 같은 결, 서버로 가지 않는다)
    const recentLookups = [t, ...get().recentLookups.filter((x) => x !== t)].slice(0, 8)
    save(RECENT_KEY, recentLookups)
    set({ lookupQuery: t, lookupSubmitted: t, recentLookups })
  },
  setHideExplicit: (hideExplicit) => {
    set({ hideExplicit })
    persist(get())
  },
  dictGroup: null,
  setDictGroup: (dictGroup) => set({ dictGroup }),

  // ---------- 커뮤니티 ----------
  askDraft: SAMPLE_ASK,
  setAskDraft: (askDraft) => set({ askDraft }),
  askTarget: '',
  setAskTarget: (askTarget) => set({ askTarget }),
  questionId: null,
  openQuestion: (id) => {
    set({ questionId: id })
    get().go('community-answer')
  },
  quizGroup: '',
  openQuiz: (group) => {
    set({ quizGroup: group })
    get().go('quiz')
  },
  dictQuery: '',
  setDictQuery: (dictQuery) => set({ dictQuery }),

  // ---------- 데모 ----------
  autoplay: false,
  setAutoplay: (autoplay) => set({ autoplay }),
  resetDemoState: () => {
    trCtrl?.abort()
    trCtrl = null
    set({
      text: SAMPLE_TEXT,
      result: null,
      resultNotice: null,
      translateError: null,
      translating: false,
      contextText: SAMPLE_CONTEXT,
      contextFrom: 'sample',
      contextTrId: null,
      context: null,
      contextFor: '',
      chips: {},
      askDraft: SAMPLE_ASK,
      askTarget: '',
      questionId: null,
      cardIdx: 0,
      caption: '',
      loginSheet: null,
      dictQuery: '',
      pendingSave: null,
      lookupQuery: '',
      lookupSubmitted: '',
      doc: null,
      docText: '',
      docNote: '',
      docBusy: false,
      docError: null,
      docAi: 'idle',
      pendingDoc: null,
      docDraft: EMPTY_DRAFT,
      docIntent: null,
      termQuery: '',
      termFocus: null,
      focusDeadline: null,
    })
  },
}))

// 화면의 말: 설명 언어가 한국어가 아니면 화면의 틀을 영어로 (lib/i18n, 유저테스트 2026-11-28 R4·R5).
// 상태가 바뀌는 그 자리에서 맞춘다 — 화면이 다시 그려지기 전에 dueText 같은 함수가 새 언어를 보게
setI18nLang(useStore.getState().docLang)
useStore.subscribe((st, prev) => {
  if (st.docLang !== prev.docLang) setI18nLang(st.docLang)
})

configureClient({
  access: () => useStore.getState().tokens?.access ?? null,
  refresh: () => useStore.getState().tokens?.refresh ?? null,
  trial: () => useStore.getState().deviceId,
  setTokens: (t) => useStore.getState().setAuth(t),
  loggedOut: () => useStore.getState().handleLoggedOut(),
})
