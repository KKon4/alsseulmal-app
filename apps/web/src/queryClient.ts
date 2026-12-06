// TanStack Query 클라이언트 (서버 상태: 카드·사전·내 정보·알림·커뮤니티)
import { QueryClient } from '@tanstack/react-query'

export const queryClient = new QueryClient({
  defaultOptions: {
    // 실패는 화면의 '다시 시도'로 — 자동 재시도는 끈다 (느린 LLM 서버에 부담)
    queries: { retry: false, refetchOnWindowFocus: false, staleTime: 15_000 },
    mutations: { retry: false },
  },
})

export const qk = {
  me: ['me'] as const,
  today: ['cards', 'today'] as const,
  learnHome: ['learn', 'home'] as const,
  learnCourse: (code: string) => ['learn', 'course', code] as const,
  dict: (q: string, group: string, safe = true) => ['dict', q, group, safe] as const,
  lookup: (q: string, my: string[], bg: string[], safe = true) => ['lookup', q, my.join(','), bg.join(','), safe] as const,
  term: (id: number, safe = true) => ['dict', 'term', id, safe] as const,
  notifications: ['notifications'] as const,
  questions: (scope: string) => ['community', 'list', scope] as const,
  question: (id: number) => ['community', 'q', id] as const,
  candidates: ['admin', 'candidates'] as const,
  quiz: (group: string) => ['quiz', group] as const,
  // 문서 읽기 (ADR-015)
  docs: ['docs', 'list'] as const,
  docSamples: ['docs', 'samples'] as const,
  docTypes: ['docs', 'types'] as const,
  deadlines: ['deadlines'] as const,
  // 서류 용어 (ADR-016)
  glossary: (lang: string) => ['docs', 'glossary', lang] as const,
  docTerms: ['docs', 'terms'] as const,
}
