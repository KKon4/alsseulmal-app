"""환경변수 기반 설정. 매직 넘버는 전부 여기에 둔다."""

from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 번역 파이프라인 단계 (명세 6장 Day 2 구현 순서). run_eval이 단계별 점수를 남길 때 바꾼다.
#   dict          : 템플릿 치환(사전)만으로 응답
#   llm           : LLM만 (탐지·슬롯 계획·예문 없음)
#   llm_dict      : 탐지 → sense → 슬롯 계획을 프롬프트에 주입
#   llm_dict_rag  : + 말투 예문·증거(RAG) 주입
#   full          : + 검증·재순위·재생성·템플릿 폴백 (기본)
PipelineStage = Literal["dict", "llm", "llm_dict", "llm_dict_rag", "full"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    APP_ENV: str = "dev"
    DATABASE_URL: str = "postgresql+psycopg://alss:change-me@db:5432/alsseulmal"  # 실제 값은 환경 변수 DATABASE_URL

    # --- LLM (app/ai/llm.py) ---
    LLM_PROVIDER: Literal["openai_compatible", "ollama", "claude_cli", "none", "fake"] = "openai_compatible"
    LLM_BASE_URL: str = "https://api.openai.com/v1"
    LLM_MODEL: str = "gpt-4o-mini"
    LLM_API_KEY: str = ""
    # 명세 기본 8초. CPU Ollama는 한 번에 10~25초가 걸려 .env에서 늘린다(README 참조).
    LLM_TIMEOUT_S: float = 8.0
    CONTEXT_TIMEOUT_S: float = 10.0
    CARDS_TIMEOUT_S: float = 15.0
    LLM_TEMPERATURE_TRANSLATE: float = 0.4
    LLM_TEMPERATURE_CONTEXT: float = 0.3
    LLM_TEMPERATURE_CARDS: float = 0.6
    LLM_MAX_TOKENS_TRANSLATE: int = 300
    LLM_MAX_TOKENS_CONTEXT: int = 500
    LLM_MAX_TOKENS_CARDS: int = 600

    # --- 임베딩 (app/ai/embed.py) ---
    EMBED_PROVIDER: Literal["openai_compatible", "local", "fake"] = "openai_compatible"
    EMBED_BASE_URL: str = ""  # 비면 LLM_BASE_URL
    EMBED_API_KEY: str = ""  # 비면 LLM_API_KEY
    EMBED_MODEL: str = "text-embedding-3-small"
    EMBED_DIM: int = 1536
    EMBED_TIMEOUT_S: float = 5.0

    # --- STT ---
    STT_PROVIDER: Literal["none", "local", "openai"] = "none"
    STT_LOCAL_MODEL: str = "small"
    STT_MAX_BYTES: int = 20 * 1024 * 1024

    # --- 문서 읽기 (11주차 피벗, ADR-015) ---
    OCR_PROVIDER: Literal["none", "tesseract", "fake"] = "tesseract"  # tesseract 실행 파일이 없으면 501 OCR_UNSUPPORTED
    OCR_LANGS: str = "kor"  # 한국어 서류 기준 (kor+eng 는 한글을 영문으로 잘못 읽는 일이 잦다)
    OCR_MAX_BYTES: int = 15 * 1024 * 1024
    OCR_MAX_PAGES: int = 5  # 글자 인식(스캔 PDF)은 앞에서부터 이 쪽수까지만 — 한 쪽에 몇 초씩 걸린다
    OCR_TEXT_MAX_PAGES: int = 60  # 글자가 든 PDF는 이 쪽수까지 그대로 읽는다 (빠르다. 길이는 DOC_MAX_CHARS 가 막는다)
    OCR_MAX_PIXELS: int = 40_000_000  # 이보다 큰 이미지는 받지 않는다 (압축 폭탄 방지)
    OCR_TIMEOUT_S: float = 90.0
    DOC_MIN_CHARS: int = 20
    DOC_MAX_CHARS: int = 30_000  # 한 번에 점검하는 글자 수 상한 (약 10쪽)
    DOC_LLM_MAX_CHARS: int = 12_000  # LLM에 보내는 원문 상한 (넘으면 앞부분만)
    DOC_LLM_TIMEOUT_S: float = 75.0
    DOC_LLM_MAX_TOKENS: int = 2400
    DOC_QA_TIMEOUT_S: float = 45.0
    DOC_QA_MAX_TOKENS: int = 800
    RATE_DOCS_PER_HOUR: int = 40  # 회원 문서 점검
    RATE_OCR_PER_HOUR: int = 30
    TRIAL_DOCS_PER_DAY: int = 6  # 비회원 체험 (규칙 단계 + AI 단계 = 문서 1건에 2회)
    # 발췌 번역 (유저테스트 R4, ADR-019) — 점검과 다른 한도 통이라 번역 때문에 하루 점검 건수가 줄지 않는다.
    # 예시 서류의 영어 번역(미리 둔 것)만 묻는 요청은 LLM을 부르지 않아 한도를 세지 않는다.
    DOC_TR_TIMEOUT_S: float = 45.0
    DOC_TR_MAX_TOKENS: int = 2000
    DOC_TR_MAX_CHARS: int = 8000  # 한 번에 받는 발췌 글자 수 합계 상한
    RATE_TR_PER_HOUR: int = 120  # 회원 (발췌는 결과마다 한 번에 묶어 보내고, 용어 시트·질문 답은 열 때마다 한 번)
    TRIAL_TR_PER_DAY: int = 30  # 비회원 체험 (하루 점검 3건 × 결과·AI 단계·용어 시트 몇 번)
    DEADLINE_STAGES: str = "7,3,1,0"  # 기한 알림을 보내는 D-day 단계
    SEASON_STAGES: str = "14,7,3"  # 시즌 알림(사업주 B)을 보내는 D-day 단계

    # --- 번역 파이프라인 ---
    PIPELINE_STAGE: PipelineStage = "full"
    DICT_ONLY_WHEN_HIT: bool = True  # 문장 전체가 검증 표현 하나 + 상대 집단 등가 표현이면 LLM 미호출
    MAX_INPUT_CHARS: int = 200
    NGRAM_MIN: int = 1  # textnorm.ngrams (스크립트·보조용)
    NGRAM_MAX: int = 4
    RAG_K: int = 8  # 시드 예문 kNN
    RAG_MAX_DISTANCE: float = 0.22  # 코사인 거리 (유사도 0.78)
    GLOSS_LEN_RATIO: float = 2.5
    CONF_LOW: float = 0.6

    # --- 학습 카드 ---
    CARDS_PER_DAY: int = 5

    # --- 본 개발 (Phase 2) ---
    APP_BASE_URL: str = "http://localhost:5173"  # 메일 링크용
    JWT_SECRET: str = "dev-insecure-change-me"  # 운영에서는 반드시 .env로
    JWT_ACCESS_MIN: int = 60
    JWT_REFRESH_DAYS: int = 14
    TRIAL_FREE_TRANSLATIONS: int = 3
    RATE_TRANSLATE_PER_MIN: int = 30
    RATE_QUESTIONS_PER_DAY: int = 10
    AUDIO_MAX_SECONDS: int = 600
    MONTHLY_API_BUDGET_KRW: int = 30000  # 0이면 무제한 (LOS-6)
    LLM_PRICE_IN_PER_1K_KRW: float = 0.2  # gpt-4o-mini 기준 근사. Ollama는 .env에서 0
    LLM_PRICE_OUT_PER_1K_KRW: float = 0.8
    PROVISIONAL_TIMEOUT_S: float = 8.0
    CONF_COS_FLOOR: float = 0.0  # e5 등 기준선이 높은 임베딩 보정 (.env에서 0.8) — 확신도 증거 항·뜻 보존 점수
    TEMPLATE_ONLY_IF_BETTER: bool = (
        False  # ⑧ LLM 문장이 검증 실패여도 템플릿이 통과할 때만 치환 (Claude면 .env에서 true)
    )
    REGEN_IF_DICT_UNUSED: bool = False  # 검증 등가 표현을 안 쓴 출력을 '실패'로 (⑥(d) 재생성·템플릿). 평가로 결정
    COMMUNITY_ROUTE_N: int = 3
    STT_PRICE_PER_MIN_KRW: float = 8.0  # Whisper API $0.006/분 근사
    TRIAL_PER_IP_PER_DAY: int = 30  # 체험 토큰을 바꿔 가며 쓰는 것 보조 한도
    LOGIN_ATTEMPTS_PER_10MIN: int = 10
    REMINDERS_ENABLED: bool = True  # 학습 리마인드 1분 루프
    MAIL_PROVIDER: Literal["console", "smtp"] = "console"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "알쓸말 <no-reply@alsseulmal.local>"
    OAUTH_KAKAO_CLIENT_ID: str = ""
    OAUTH_KAKAO_CLIENT_SECRET: str = ""
    OAUTH_GOOGLE_CLIENT_ID: str = ""
    OAUTH_GOOGLE_CLIENT_SECRET: str = ""

    # --- 번역 v2 (ADR-008 §2) — 단계별 손잡이. 수치는 평가(make eval)로 보정한다 ---
    TRANSLATE_CANDIDATES: int = 1  # ⑤ LLM 후보 수 (CPU 1, API LLM 2~3). >1이면 비스트리밍 n개 → ⑥ 재순위
    SPOT_FUZZY_RATIO: float = 0.9  # ① 짧은 span 오타 허용 (rapidfuzz ratio)
    SPOT_MIN_CHARS: int = 2  # ① 인덱스에 올리는 표면형 최소 글자
    LEXICON_REFRESH_S: int = 300  # ① 메모리 렉시콘 인덱스 재적재 주기 (초)
    SENSE_W_GROUP: float = 0.5  # ② 출발 집단 사용 비중 (주 집단 ∈ src면 ≥ 0.8; usage 비면 1.0 / 0.4)
    SENSE_W_CONTEXT: float = 0.3  # ② 문장 ↔ sense.centroid 코사인 (없으면 0.5)
    SENSE_W_STATUS: float = 0.2  # ② seed·verified 1.0 / ai_candidate 0.5
    PLAN_TGT_USAGE_MIN: float = 0.15  # ③(b) 렉시콘 검색: 상대 집단 사용 비중 최소 (또는 주 집단 = tgt)
    PLAN_TGT_K: int = 4  # ③(b) 렉시콘 검색 k
    STYLE_K: int = 6  # ④ 말뭉치 kNN k
    STYLE_MAX_DISTANCE: float = 0.25  # ④ 말뭉치 kNN 거리 상한
    STYLE_PRIOR_MIN: float = 0.2  # ④ corpus_sources.group_priors[tgt] 이 이상인 출처만
    STYLE_MIN_QUALITY: float = 0.5  # ④ corpus_sents.quality 하한
    STYLE_TERM_SENTS: int = 3  # ④(b) 계획한 상대 표현이 든 말뭉치 문장 수 (작은 로컬 LLM 3, Claude 5~6)
    STYLE_EVIDENCE_PER_SENSE: int = 2  # ④ 고른 sense마다 출발 표현 증거 문장 수 (로컬 2, Claude 3)
    VERIFY_MEANING_COS: float = 0.84  # ⑥(c) 표준어 풀이문 ↔ 출력 코사인 하한 (e5 기준선 0.82 위). 0이면 검사 안 함
    VERIFY_LEFTOVER_USAGE_MAX: float = 0.1  # ⑥(b) 출력에 남은 표현의 상대 집단 사용 비중이 이하면 '출발 Slang 잔존'
    CONF2_W_RESOLVE: float = 0.4  # ⑦ 해결된 span 비율 × sense 점수
    CONF2_W_VERIFY: float = 0.3  # ⑦ 검증 점수
    CONF2_W_EVIDENCE: float = 0.2  # ⑦ 예문·말뭉치 최고 유사도 (CONF_COS_FLOOR 보정)
    CONF2_W_GLOSS: float = 0.1  # ⑦ 1 − gloss

    # --- 근거 기반 해석·심판·즉시 학습 (ADR-010) ---
    EVIDENCE_ENABLED: bool = True  # ② 사전에 없는 표현의 말뭉치 사용례 검색
    EVIDENCE_MAX_TOKENS: int = 3  # 한 문장에서 찾는 낯선 어절 수
    EVIDENCE_K: int = 6  # 표현당 사용례 수 (프롬프트에 넣는 양)
    EVIDENCE_OOV_SCORE: float = -23.0  # kiwi 분석 점수(글자당 보정) 이하면 낯선 말 (표준어 -11~-21, 신조어 -25~-39)
    EVIDENCE_TIMEOUT_MS: int = 600  # 말뭉치 조회 statement_timeout
    EVIDENCE_COUNT_CAP: int = 50  # 건수 세는 상한
    EVIDENCE_MIN_FOR_ESTIMATE: int = 3  # 이보다 적으면 '말뭉치 추정' 불가 → 모름
    JUDGE_ENABLED: bool = True  # ④ 독립 심판 LLM 호출 (지어낸 뜻·뜻 보존·어조)
    JUDGE_MAX_TOKENS: int = 300
    UNKNOWN_CONF_MAX: float = 0.25  # 모르는 말로 답했을 때 확신도 상한
    CORPUS_EST_CONF_MAX: float = 0.55  # 말뭉치 사용례로만 추정한 뜻의 확신도 상한
    CANDIDATE_CONF_MAX: float = 0.6  # 미검증 사전 후보(ai_candidate) 뜻만으로 옮긴 경우 상한
    KNOWLEDGE_ONLY_MIN_CONF: float = (
        0.85  # 사용례·조사·사전이 전혀 없을 때 LLM '지식'만으로 뜻을 단언하려면 이 확신 이상
    )
    LEARN_ENABLED: bool = True  # ⑤ 사용례 충분한 미등록 표현은 응답 뒤 Claude 초안→사전 승격
    LEARN_MIN_COUNT: int = 3
    LEARN_DELAY_S: float = 1.0
    LEARN_CONCURRENCY: int = 2  # 동시에 도는 즉시 학습 작업 수
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    TRANSLATE_CACHE_TTL_S: int = 3600  # 같은 입력·집단·상황은 1시간 안에 LLM을 다시 부르지 않는다 (구독 사용량 절약)
    # 지식DB (ADR-010 §5): 사전·말뭉치에 없는 말은 Claude가 최신 정보로 조사 → llm_knowledge에 축적 → 다음부터 거기서 답
    RESEARCH_ENABLED: bool = True
    RESEARCH_WEB: bool = True  # claude_cli 브리지의 '<model>-web' (웹 검색 허용)로 조사
    RESEARCH_TIMEOUT_S: float = 25.0  # 요청 안에서 기다리는 상한 (넘으면 이번엔 모름). 브리지 슬롯을 오래 잡지 않게
    RESEARCH_CONF_MAX: float = 0.6  # 지식DB로만 답할 때 확신도 상한
    RESEARCH_TTL_DAYS: int = 7  # known=false 결과는 이 기간 뒤 다시 조사
    LEARN_KNOWLEDGE_MIN_CONF: float = 0.7  # 조사 결과가 이 이상이면 사전(ai_candidate)으로도 올린다

    # --- 말뭉치 수집·채굴 (data/collect, ADR-008 3장) ---
    CORPUS_MAX_GB: float = 10.0  # corpus_* 테이블(인덱스 포함) 합계 상한
    COLLECT_DELAY_S: float = 2.0  # 같은 사이트 요청 간격
    COLLECT_USER_AGENT: str = "alsseulmal-collector/0.1 (+slang lexicon research; contact: ops@alsseulmal.local)"
    COLLECT_ENABLED_SOURCES: str = ""  # 비면 corpus_sources.enabled 기준. 쉼표 목록이면 그 출처만
    HF_TOKEN: str = ""
    REDDIT_CLIENT_ID: str = ""
    REDDIT_CLIENT_SECRET: str = ""
    REDDIT_USER_AGENT: str = "linux:alsseulmal-collector:0.1 (slang lexicon research)"
    URIMALSAEM_KEY: str = ""
    MINE_MIN_FREQ: int = 5  # 말뭉치 후보 최소 빈도
    MINE_DRAFT_BATCH: int = 20
    MINE_AUTO_VERIFY_GLOSS: bool = True  # 참고 사전 뜻이 있으면 verified(gloss_source=사전)
    MINE_AUTO_VERIFY_MIN_CONF: float = 0.6  # + LLM 초안 confidence 하한
    MINE_TAG_BATCH: int = 2000  # tag_corpus 한 배치 문장 수
    MINE_EMBED_BATCH: int = 256  # 표현이 든 문장 임베딩 배치
    MINE_EVIDENCE_PER_SENSE: int = 50  # sense_evidence 상위 N (quality 순)
    MINE_SENSE_USAGE_FLOOR: float = 0.5  # sense 자기 집단 사용 비중 하한 (시드가 홈 집단을 잃지 않게)
    MINE_SAMPLE: int = 300000  # mine_terms 출처별 표본 문장 수
    MINE_KIWI_WORKERS: int = 4  # 채굴용 kiwi 스레드 (탐지용은 1)
    MINE_CORPUS_STOP_RATIO: float = 0.9  # corpus_sents 크기가 CORPUS_MAX_GB×이 비율 이상이면 임베딩 중단

    @model_validator(mode="after")
    def _prod_guard(self) -> "Settings":
        # 운영에서 기본·짧은 JWT 비밀값으로 뜨지 않게 (LOS-5)
        if self.APP_ENV == "prod" and (self.JWT_SECRET == "dev-insecure-change-me" or len(self.JWT_SECRET) < 32):
            raise ValueError("APP_ENV=prod 에서는 JWT_SECRET을 32자 이상 무작위 값으로 설정하세요")
        if self.MAIL_PROVIDER == "smtp" and not self.SMTP_HOST:
            # 조용히 console로 떨어지면 재설정 링크가 로그에 남는다 (QA2-10)
            raise ValueError("MAIL_PROVIDER=smtp 인데 SMTP_HOST가 비었어요")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
