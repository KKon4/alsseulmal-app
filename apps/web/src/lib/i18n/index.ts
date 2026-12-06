// 화면의 말을 고른 언어로 (유저테스트 2026-11-28, R4·R5: 영어를 골라도 화면의 틀이 한국어였다).
// 화면은 한국어로 그린다. 설명 언어가 한국어가 아니면, 그려진 글자를 영어 사전으로 바꾼다 — 사전의 열쇠는 화면의 한국어 문구 그대로다.
// 프로토타입(prototype/v3/i18n.js)과 같은 방식 · 같은 사전(en.json)이다. 한쪽을 고치면 다른 쪽도 고친다.
//  · 서버가 보낸 한국어(기한 띠·메모·근거·어디서)도 같은 사전으로 옮긴다 — 화면 코드는 한국어만 알면 된다
//  · 사전에 없는 말은 한국어 그대로 둔다 — 틀리게 옮기느니 원문. 빠진 말은 i18nMisses() 로 모아 훑기(e2e/sweep.mjs)가 잡는다
//  · 서류의 원문(발췌 · 원문 전체 · 입력 칸)과 data-nt 를 붙인 곳(사실 값 · 서류에 적힌 말 · 언어 이름 · 사람 이름)은 건드리지 않는다
//  · '{n}' 이 든 열쇠는 틀이다: "기한 {n}건" → "{n} deadlines". 가운뎃점(' · ')으로 이은 말은 조각마다 옮긴다
//    {n}·{n2}… = 숫자(날짜·시각 포함) · {raw}·{raw2}… = 그대로 두는 글자(사용자가 친 말 · 서류에서 온 값) · 그 밖의 이름 = 사전에 있으면 옮기는 글자
//  · 영어 사전 하나뿐이다 — 中文 · Tiếng Việt · 日本語 를 고르면 설명은 그 언어(AI)로, 화면의 틀은 영어로 나온다
import RAW from './en.json'

type Pattern = { re: RegExp; names: string[]; en: string; len: number; dotted: boolean }
type Kept = { ko: string; en: string }

const HANGUL = /[가-힣]/
const SKIP = '.fulltext, textarea, [data-nt], script, style'
const ATTRS = ['placeholder', 'aria-label', 'title'] as const
const ATTR_SEL = '[placeholder],[aria-label],[title]'

const EN: Record<string, string> = {}
const patterns: Pattern[] = []
for (const [k, v] of Object.entries(RAW as Record<string, string>)) {
  if (k.startsWith('//')) continue // 사전 안의 구획 이름
  EN[k] = v
  if (!k.includes('{')) continue
  const names: string[] = []
  const src = k
    .replace(/[.*+?^$()|[\]\\]/g, '\\$&')
    .replace(/\{(\w+)\}/g, (_m, n: string) => (names.push(n), /^n\d*$/.test(n) ? '([0-9][0-9,.:/~-]*)' : '(.+?)'))
  patterns.push({ re: new RegExp('^' + src + '$'), names, en: v, len: k.replace(/\{\w+\}/g, '').length, dotted: k.includes(' · ') })
}
patterns.sort((a, b) => b.len - a.len) // 글자가 많이 정해진 틀부터

let on = false
let touched = false // 한 번이라도 옮긴 적이 있다 (없으면 한국어 화면에서는 아무것도 하지 않는다)
let busy = false
const miss = new Set<string>()
const seen = new Map<string, string>()
const textOrig = new WeakMap<Node, Kept>()
const attrOrig = new WeakMap<Element, Record<string, Kept>>()
const norm = (s: string) => s.replace(/\s+/g, ' ').trim()

/** 틀에 맞춰 옮긴다. dotted = 가운뎃점(' · ')까지 정해 둔 틀만 본다 */
function byPattern(key: string, dotted: boolean): string | null {
  for (const p of patterns) {
    if (dotted && !p.dotted) continue
    const m = p.re.exec(key)
    if (!m) continue
    let out = p.en
    p.names.forEach((n, j) => {
      const v = m[j + 1]
      const t = /^raw\d*$/.test(n) ? null : lookup(v, true)
      out = out.split('{' + n + '}').join(t ?? v)
    })
    return out
  }
  return null
}
/** 한글이 글자의 3할을 넘을 때만 '빠진 말'로 센다 — 영어 문장 안에 섞인 한국어(서류에서 온 이름·기관)는 세지 않는다 */
const missable = (key: string) => (key.match(/[가-힣]/g) ?? []).length * 10 >= (key.match(/[가-힣A-Za-z]/g) ?? []).length * 3

/**
 * 한국어 문구 → 영어. 옮길 것이 없으면 null.
 * 순서: 사전 그대로 → (가운뎃점으로 이은 말이면) 가운뎃점까지 정해 둔 틀 → 조각마다 → 그 밖의 틀.
 * 조각을 먼저 보는 까닭: '{x} 기준' 같은 틀이 가운뎃점 너머까지 삼키면 조각이 섞인다.
 */
function lookup(ko: string, quiet: boolean): string | null {
  const key = norm(ko)
  if (!key || !HANGUL.test(key)) return null
  if (Object.prototype.hasOwnProperty.call(EN, key)) return EN[key]
  let parts: string[] | null = null
  let hit = false
  if (key.indexOf(' · ') > 0) {
    const dotted = byPattern(key, true)
    if (dotted != null) return dotted
    let all = true
    parts = key.split(' · ').map((x) => {
      const t = lookup(x, true)
      if (t != null) {
        hit = true
        return t
      }
      if (HANGUL.test(x)) all = false
      return x
    })
    if (all) return parts.join(' · ')
  }
  const whole = byPattern(key, false)
  if (whole != null) return whole
  if (key.startsWith('· ')) {
    const rest = lookup(key.slice(2), quiet) // 앞 조각에 이어 붙는 말
    return rest == null ? null : '· ' + rest
  }
  if (parts) {
    // 조각 가운데 못 옮긴 것 — 서류에서 온 이름·값이면 그대로가 맞고, 화면의 말이면 사전에 빠진 것이다
    if (!quiet) for (const x of key.split(' · ')) if (HANGUL.test(x) && lookup(x, true) == null && missable(x)) miss.add(x)
    return hit ? parts.join(' · ') : null
  }
  if (!quiet && missable(key)) miss.add(key)
  return null
}

const keepSpace = (ko: string, en: string) => /^\s*/.exec(ko)![0] + en + /\s*$/.exec(ko)![0]

function textNode(node: Text) {
  const p = node.parentElement
  const cur = node.nodeValue ?? ''
  const rec = textOrig.get(node)
  // 발췌는 서류의 원문, 그 아래의 번역은 이미 고른 언어 — 옮기지 않는다.
  // 앱의 말인 꼬리표(.q-label)·번역 상태 안내(.q-note)와 '없어요' 안내 상자는 옮긴다 (유저테스트 R4, ADR-019)
  if (!p || p.closest(SKIP) || (p.closest('.quote-box:not(.missing)') && !p.closest('.q-label, .q-note'))) return
  const ko = rec && (rec.en === cur || rec.ko === cur) ? rec.ko : cur
  if (!on) {
    if (rec && cur !== ko) node.nodeValue = ko
    return
  }
  const found = lookup(ko, false)
  if (found == null) return
  seen.set(norm(ko), found)
  const en = keepSpace(ko, found)
  textOrig.set(node, { ko, en })
  if (cur !== en) node.nodeValue = en
}

function attrsOf(el: Element) {
  if (el.closest('script, style')) return
  const store = attrOrig.get(el) ?? {}
  for (const a of ATTRS) {
    const cur = el.getAttribute(a)
    if (cur == null) continue
    const rec = store[a]
    const ko = rec && (rec.en === cur || rec.ko === cur) ? rec.ko : cur
    if (!on) {
      if (rec && cur !== ko) el.setAttribute(a, ko)
      continue
    }
    const en = lookup(ko, a === 'title')
    if (en == null) continue
    seen.set(norm(ko), en)
    store[a] = { ko, en }
    attrOrig.set(el, store)
    if (cur !== en) el.setAttribute(a, en)
  }
}

/** root 아래의 글자와 속성을 지금 언어로 맞춘다 (한국어로 돌아가면 원래 글자로 되돌린다) */
export function applyI18n(root: Node | null = typeof document === 'undefined' ? null : document.body) {
  if (!root || busy || (!on && !touched)) return
  busy = true
  try {
    if (on) touched = true
    if (root.nodeType === 3) textNode(root as Text)
    else if (root.nodeType === 1) {
      const el = root as Element
      const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
      const list: Text[] = []
      for (let n = w.nextNode(); n; n = w.nextNode()) list.push(n as Text)
      list.forEach(textNode)
      const els = Array.from(el.querySelectorAll(ATTR_SEL))
      if (el.matches(ATTR_SEL)) els.unshift(el)
      els.forEach(attrsOf)
    }
  } finally {
    busy = false
  }
}

/** 화면의 틀을 영어로 낼 것인가 — 설명 언어가 한국어가 아닐 때 */
export const i18nOn = () => on

/** 설명 언어가 바뀌었다: 화면의 말을 맞추고 문서의 lang 을 바꾼다 */
export function setI18nLang(lang: string) {
  const next = lang !== 'ko'
  if (typeof document !== 'undefined') document.documentElement.lang = next ? 'en' : 'ko'
  if (next === on) return
  on = next
  applyI18n()
}

/** 화면 밖으로 나가는 말(확인 창 · 기기 알림 · 캘린더 파일)을 고른 언어로. 한국어 화면이거나 사전에 없으면 그대로 */
export function tx(ko: string): string {
  return on ? (lookup(ko, true) ?? ko) : ko
}

let observer: MutationObserver | null = null
/** 화면이 다시 그려질 때마다 따라간다 (그리는 쪽은 한국어만 알면 된다). 한 번만 건다 */
export function startI18n() {
  if (observer || typeof MutationObserver === 'undefined' || typeof document === 'undefined') return
  observer = new MutationObserver((muts) => {
    if (busy || (!on && !touched)) return
    const todo: Node[] = []
    for (const m of muts) {
      if (m.type === 'childList') m.addedNodes.forEach((x) => !todo.includes(x) && todo.push(x))
      else if (!todo.includes(m.target)) todo.push(m.target)
    }
    for (const x of todo) if (x.isConnected) applyI18n(x)
  })
  observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: [...ATTRS] })
  applyI18n()
}

/** 영어 화면에서 사전에 없어 한국어로 남은 말 (훑기·테스트용) */
export const i18nMisses = () => [...miss]
/** 영어로 옮긴 말 전부 {한국어: 영어} — 옮긴 뒤에도 한글이 남은 것(반만 옮긴 말)을 훑기가 본다 */
export const i18nSeen = () => Object.fromEntries(seen)
export function clearI18nLog() {
  miss.clear()
  seen.clear()
}
/** 사전의 문구 수 */
export const i18nSize = Object.keys(EN).length

/** 테스트 사이에 남은 상태를 지운다 (한국어 · 아직 옮긴 적 없음) */
export function resetI18n() {
  on = false
  touched = false
  clearI18nLog()
  if (typeof document !== 'undefined') document.documentElement.lang = 'ko'
}
