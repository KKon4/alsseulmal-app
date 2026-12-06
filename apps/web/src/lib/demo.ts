// 데모 자동 재생 — 사람이 누르는 것과 같은 버튼을 순서대로 누른다.
// 흐름은 프로토타입 v3(prototype/v3/demo.js)와 같다: 시작(어떤 서류인가) → 예시 서류 점검(확인할 곳을 눌러 편다·원문 대조) → 글 안의 용어 → 기한 카드 → 용어 탭.
// 피벗 전의 조직 고르기·번역·학습·커뮤니티 화면은 거치지 않는다 (ADR-016).
// 진짜 API를 부르므로 고정 대기 대신 '결과가 나올 때까지' 기다린다. AI 단계가 느리면 45초보다 길어진다.
// 로그인 안 한 상태면 데모용 일회 계정으로 가입해 진행하고, 끝나면 원래 세션·설정으로 되돌린다.
// 내 계정으로 돌렸다면 데모가 넣은 예시 서류는 끝날 때 지운다 (그 서류의 기한 카드도 함께 지워진다).
import { api } from '../api/client'
import { useStore } from '../store'
import { uuid4 } from './uuid'

export type DemoHandle = { cancel: () => void; done: Promise<void> }
class Cancelled extends Error {}

/** 데모용 일회 계정 가입 (토큰은 sessionStorage에만 — 사용자의 자동 로그인 정보를 덮지 않는다).
 *  비밀번호는 데모마다 새로 만든 무작위 값 — 가입 응답의 토큰으로만 쓰고 다시 로그인하지 않는다 (코드에 고정 비밀번호를 두지 않는다) */
async function signupThrowaway() {
  const email = `demo-${uuid4().slice(0, 8)}@demo.local`
  // 체험 토큰을 보내면 이 기기의 체험 번역이 데모 계정으로 옮겨진다 → 보내지 않는다
  const r = await api.signup({ email, password: `d-${uuid4()}`, nickname: '데모', agree_terms: true, agree_marketing: false }, { trial: false })
  const st = useStore.getState()
  st.setAuth(r.tokens, false)
  await st.afterAuth(r.user, { isNew: true })
}

export function startDemo(onProgress: (stepIdx: number, total: number) => void): DemoHandle {
  let cancelled = false
  const st = () => useStore.getState()
  const check = () => {
    if (cancelled) throw new Cancelled()
  }
  const wait = (ms: number) =>
    new Promise<void>((res, rej) => {
      if (cancelled) return rej(new Cancelled())
      setTimeout(() => (cancelled ? rej(new Cancelled()) : res()), ms)
    })
  const until = async (pred: () => boolean, timeoutMs = 180_000) => {
    const t0 = Date.now()
    while (!pred()) {
      check()
      if (Date.now() - t0 > timeoutMs) return false
      await wait(200)
    }
    return true
  }
  const q = (sel: string) => document.querySelector<HTMLElement>(sel)
  const click = async (sel: string, timeoutMs = 10_000) => {
    await until(() => !!q(sel), timeoutMs)
    q(sel)?.click()
  }
  const caption = (c: string) => st().setCaption(c)

  const closeSheet = () => q('#termSheet [aria-label="닫기"]')?.click()
  let created: number | null = null // 데모가 넣은 예시 서류 (내 계정이면 끝날 때 지운다)

  // 프로토타입 v3 의 데모와 같은 순서 (API 응답은 기다린다)
  const steps: (() => Promise<void>)[] = [
    async () => {
      st().resetDemoState()
      useStore.setState({ started: false, segment: '' }) // 시작 화면부터 보여 준다 — 끝나면 restore 가 되돌린다
      st().go('splash')
      caption('')
      await wait(1500)
    },
    async () => {
      st().go('start') // ① 어떤 서류를 읽나
      await wait(1600)
    },
    async () => {
      await click('#start [data-segment="A"]')
      await wait(1400)
    },
    async () => {
      await click('#btnStart')
      await until(() => st().screen === 'docs', 5000)
      await wait(1600)
    },
    async () => {
      // ② 예시 서류(임대차계약서) 점검 — 규칙 결과는 바로 온다
      await click('#docs [data-sample="lease"]', 15_000)
      await until(() => !!q('#doc #docSummary') || !!st().docError || !!st().loginSheet, 30_000)
      created = st().doc?.id ?? null
      await wait(3200)
    },
    async () => {
      await until(() => st().docAi !== 'loading', 45_000) // AI 쉬운 설명은 뒤에 합쳐진다 — 느리면 기다리지 않고 넘어간다
      await wait(2200)
    },
    async () => {
      // 확인할 곳은 접힌 줄 — 눌러서 편다 (쉬운 설명 + 원문 발췌 + 확인할 것 + 근거 · 확신도)
      await click('#doc .finding .f-head', 5000)
      caption('③ 눌러서 편다 — 쉬운 설명 + 원문 발췌 + 확인할 것 + 근거 · 확신도')
      await wait(3400)
    },
    async () => {
      // 발췌 안의 밑줄 친 말 → 그 자리에서 쉬운 뜻과 그 말이 적힌 문장
      if (q('#doc .finding.open .tm')) {
        await click('#doc .finding.open .tm', 3000)
        if (await until(() => !!q('#termSheet'), 5000)) {
          caption('③ 밑줄 친 말을 누르면 — 쉬운 뜻과 그 말이 적힌 문장')
          await wait(3400)
          closeSheet()
        }
      }
      await wait(500)
    },
    async () => {
      await click('#tabbar [data-tab="deadlines"]') // ④ 기한 카드
      await until(() => !!q('#deadlineNext') || !!q('#deadlines [role="alert"]'), 20_000)
      await wait(3600)
    },
    async () => {
      await click('#tabbar [data-tab="terms"]') // ⑤ 용어 탭 — 넣은 서류마다 나온 말
      await until(() => !!q('#terms .term-doc') || !!q('#terms .empty'), 20_000)
      await wait(2600)
    },
    async () => {
      await click('#terms .term-doc .termrow', 5000)
      if (await until(() => !!q('#termSheet'), 5000)) {
        await wait(3400)
        closeSheet()
      }
      await wait(400)
    },
    async () => {
      await click('#tabbar [data-tab="docs"]')
      await wait(200) // 화면 전환 effect가 자막을 덮은 뒤에 엔딩 자막
      caption('알쓸말 · 받은 서류, 위험과 기한까지 읽기')
      await wait(2800)
    },
  ]

  const done = (async () => {
    // 데모가 사용자의 세션·설정(로그인·읽는 서류·설명 언어·수준·시작 화면 여부)을 바꾸지 않게 끝나면 되돌린다
    const snap = st().snapshot()
    st().setAutoplay(true)
    try {
      if (!snap.tokens) {
        caption('데모 계정을 만드는 중…')
        await signupThrowaway()
      }
      for (let i = 0; i < steps.length; i++) {
        check()
        onProgress(i, steps.length)
        await steps[i]()
      }
      onProgress(steps.length, steps.length)
    } catch (e) {
      if (!(e instanceof Cancelled)) {
        console.error(e)
        caption('데모를 진행하지 못했어요. 서버 상태를 확인해 주세요.')
      }
    } finally {
      st().setAutoplay(false)
      const cap = st().caption
      // 내 계정으로 돌렸으면 데모가 넣은 예시 서류를 지운다 (일회 계정의 것은 계정과 함께 버려진다)
      if (snap.tokens && created !== null) await api.deleteDoc(created).catch(() => undefined)
      await st().restore(snap)
      if (!snap.tokens) st().clearResult() // 데모 계정의 결과는 남기지 않는다
      if (st().screen === 'doc') st().go('docs') // 중간에 멈췄으면: 방금 비운 점검 결과 화면에 남지 않게
      st().setCaption(cap)
    }
  })()
  return { cancel: () => (cancelled = true), done }
}
