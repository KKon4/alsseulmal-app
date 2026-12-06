import { features } from './features'

// 11주차 피벗(ADR-015·016): 주요 탭 = 문서 · 기한 · 용어 · 설정 — 보고서 그림 6의 탭.
// '용어' = 넣은 서류에 나온 어려운 말(서류 용어). 피벗 전의 조직 말 학습(O1)은 기능 스위치 뒤에 있다
export type MainTab = 'docs' | 'deadlines' | 'terms' | 'settings'
const MAIN: { tab: MainTab; label: string }[] = [
  { tab: 'docs', label: '문서' },
  { tab: 'deadlines', label: '기한' },
  { tab: 'terms', label: '용어' },
  { tab: 'settings', label: '설정' },
]
export const mainTabs = () => MAIN

// 옵션 모듈 O1(조직 말 학습, 기능 스위치 `o1`) 안의 하위 탭 — 예전 주요 탭(찾기 · 학습 · 사전)
export type TabKey = 'lookup' | 'translate' | 'context' | 'learn' | 'dictionary'
const ALL: { tab: TabKey; label: string; flag?: keyof typeof features }[] = [
  { tab: 'lookup', label: '찾기' },
  { tab: 'translate', label: '번역', flag: 'sentenceTranslate' },
  { tab: 'context', label: '해설', flag: 'sentenceTranslate' },
  { tab: 'learn', label: '학습' },
  { tab: 'dictionary', label: '사전' },
]
/** O1 안의 하위 탭 — 기능 스위치가 꺼진 것은 숨긴다 (ADR-011: 기본은 찾기 · 학습 · 사전) */
export const tabs = () => ALL.filter((t) => !t.flag || features[t.flag])
