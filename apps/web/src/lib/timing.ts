// 폴링 간격 등 시간 값 — 테스트에서 줄일 수 있게 한곳에 모은다
export const timing = {
  /** 저장 작업(job) 폴링 간격 */
  jobPollMs: 1500,
  /** 녹음 전사 폴링 간격 (명세 6.3: 3초) */
  sttPollMs: 3000,
  /** 작업 폴링 최대 대기 */
  jobTimeoutMs: 5 * 60_000,
  /** 답변 화면: 답변이 오기 전 새로고침 간격 */
  answerRefetchMs: 10_000,
}
