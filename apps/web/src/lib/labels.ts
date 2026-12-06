import type { Group, GroupPick } from '../api/client'

export type Pick = { gen: string; orgs: string[] }
export type TargetPick = { gen: string; orgs: string[]; lang: string }

// '한국어'는 Slang 집단이 아니라 '외국어 없음'이라는 뜻 → 요청에 넣지 않는다
export const NO_FOREIGN = 'lang_ko'

export function srcGroups(me: Pick): string[] {
  return [me.gen, ...me.orgs].filter(Boolean)
}
/** 찾기·사전의 '내 집단' — 조직 먼저 (ADR-011: 우리 조직에서의 뜻이 1순위, 세대는 비교용) */
export function myGroups(me: Pick): string[] {
  return [...me.orgs, me.gen].filter(Boolean)
}
/** 온보딩에서 고른 우리 조직 (없으면 '') */
export function orgOf(me: Pick): string {
  return me.orgs[0] ?? ''
}
export function tgtGroups(you: TargetPick): string[] {
  return [you.gen, ...you.orgs, you.lang !== NO_FOREIGN ? you.lang : ''].filter(Boolean)
}

/** 코드 → id (본 개발 요청은 src_group_ids / tgt_group_ids) */
export function idsOf(groups: Group[], codes: string[]): number[] {
  return codes.map((c) => groups.find((g) => g.code === c)?.id).filter((x): x is number => typeof x === 'number')
}
export function groupByCode(groups: Group[], code: string): Group | undefined {
  return groups.find((g) => g.code === code)
}

/** 서버의 GroupPick(lang null = 한국어) → 화면 선택값 */
export function pickFromServer(p: GroupPick | undefined, fallback: Pick): Pick {
  return { gen: p?.gen || fallback.gen, orgs: p?.orgs?.length ? p.orgs : fallback.orgs }
}
export function targetFromServer(p: GroupPick | undefined, fallback: TargetPick): TargetPick {
  return { gen: p?.gen || fallback.gen, orgs: p?.orgs?.length ? p.orgs : fallback.orgs, lang: p?.lang || NO_FOREIGN }
}

export function labelOf(groups: Group[], code: string): string {
  return groups.find((g) => g.code === code)?.label ?? code
}
export function shortLabel(label: string): string {
  return label.replace(/\+$/, '')
}

/** '20대 · 신입/이직' */
export function joinLabels(groups: Group[], codes: string[]): string {
  return codes.map((c) => labelOf(groups, c)).join(' · ')
}

/** 상단 집단 칩·결과 라벨용: '50대 · 개발팀' */
export function youShort(groups: Group[], you: TargetPick): string {
  const parts = [shortLabel(labelOf(groups, you.gen))]
  if (you.orgs[0]) parts.push(labelOf(groups, you.orgs[0]))
  return parts.join(' · ')
}

// 외국어 결과 줄 라벨: 'EN (Gen Z)'
export const FOREIGN_LABEL: Record<string, string> = { lang_en_genz: 'EN (Gen Z)', lang_ja: 'JA' }

// 사전 태그 색 (프로토타입: 개발팀 teal, 20대 accent, 기획팀 yellow)
export function tagClass(groups: Group[], code: string): string {
  const g = groups.find((x) => x.code === code)
  if (!g) return ''
  if (g.axis === 'gen') return 'accent'
  if (code === 'org_plan') return 'yellow'
  if (g.axis === 'org') return 'teal'
  return ''
}

/** 답변자·레벨 표시: '20대 네이티브 Lv.3' */
export function nativeLabel(groups: Group[], code: string, level: number): string {
  return `${shortLabel(labelOf(groups, code))} 네이티브 Lv.${level}`
}
