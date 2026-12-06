/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** 운영 빌드에서 데모 무대(?demo=1)를 켤 때만 'true' */
  readonly VITE_ENABLE_DEMO?: string
  /** 기능 스위치 (ADR-011): 'community,voice,foreign,sentenceTranslate' 또는 'all' */
  readonly VITE_FEATURES?: string
}
