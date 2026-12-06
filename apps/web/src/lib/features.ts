// 기능 스위치 (ADR-011): 중간 발표 피벗에서 데모 핵심 플로우(찾기 → 뜻·비교 → 카드 → 퀴즈) 밖으로 뺀 기능.
// 코드는 그대로 두고 기본은 전부 꺼짐 — `VITE_FEATURES=community,voice` 또는 `VITE_FEATURES=all`로 켠다.
// ADR-016: 피벗 전의 조직 말 학습(옵션 모듈 O1)도 같은 방식으로 숨긴다 — '용어' 탭은 넣은 서류의 용어를 보여 준다.
export type FeatureKey = 'sentenceTranslate' | 'voice' | 'foreign' | 'community' | 'o1'

const raw = String(import.meta.env.VITE_FEATURES ?? '')
  .split(',')
  .map((s) => s.trim())
  .filter(Boolean)
const on = (k: FeatureKey) => raw.includes('all') || raw.includes(k)

/** 테스트에서 바꿔 끼울 수 있게 객체로 둔다 (읽는 쪽은 렌더 시점에 읽는다) */
export const features: Record<FeatureKey, boolean> = {
  /** Slang→Slang 문장 변환(번역 탭)·맥락 해설 탭 — 지연이 커서 핵심 플로우에서 제외 */
  sentenceTranslate: on('sentenceTranslate'),
  /** 실시간 음성·녹음 파일 입력 */
  voice: on('voice'),
  /** 외국어 Slang(국가 축) */
  foreign: on('foreign'),
  /** 커뮤니티 질문·답변·질문함·레벨·인증 퀴즈·단어 검증 */
  community: on('community'),
  /** 옵션 모듈 O1 — 조직 말 학습(조직·세대 고르기 → 찾기 · 학습 · 사전). 켜야 화면·설정·딥링크가 열린다 */
  o1: on('o1'),
}

/** 옵션 모듈 O1 이 열려 있는가: 빌드 스위치가 켜져 있고 사용자가 설정에서 끄지 않았을 때 */
export const o1On = (userSetting: boolean) => features.o1 && userSetting
