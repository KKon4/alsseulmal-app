"""SQLAlchemy 모델 — 본 개발명세서 4장 (프로토타입 7테이블 + 본 개발 테이블).

프로토타입 컬럼(device_id 등)은 지우지 않고 남겨 두었다(하위 호환·데이터 보존).
명세 4장 표에 없는 컬럼·테이블은 주석으로 표시했다.
"""

from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.settings import get_settings

EMBED_DIM = get_settings().EMBED_DIM


class Base(DeclarativeBase):
    pass


class Group(Base):
    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    axis: Mapped[str] = mapped_column(String(8))  # gen | org | lang
    code: Mapped[str] = mapped_column(String(40), unique=True)
    label: Mapped[str] = mapped_column(String(60))
    style: Mapped[str] = mapped_column(Text, default="")  # 말투 설명 한 줄 (프롬프트 [집단 프로필])
    sort: Mapped[int] = mapped_column(Integer, default=0)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id"))


class SlangTerm(Base):
    __tablename__ = "slang_terms"
    id: Mapped[int] = mapped_column(primary_key=True)
    surface: Mapped[str] = mapped_column(String(120), unique=True)
    variants: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    lang: Mapped[str] = mapped_column(String(8), default="ko")
    status: Mapped[str] = mapped_column(String(16), default="seed")  # seed | ai_candidate | verified | deprecated
    source: Mapped[str] = mapped_column(String(16), default="seed")  # seed | user_saved | community | ai
    # 피드백 루프(8.4): 이 후보를 만든 저장 번역. '내 저장' 표시용. 본 개발에서는 saved_items로 대체
    source_translation_id: Mapped[int | None] = mapped_column(ForeignKey("translations.id", ondelete="SET NULL"))
    # v2 (ADR-008): 기본형·품사, 집단별 사용 비중 {code: 0~1}, 말뭉치 문장 수
    lemma: Mapped[str | None] = mapped_column(String(120))
    pos: Mapped[str | None] = mapped_column(String(12))
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    freq: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    senses: Mapped[list["Sense"]] = relationship(back_populates="term", cascade="all, delete-orphan")


class Sense(Base):
    __tablename__ = "senses"
    __table_args__ = (UniqueConstraint("term_id", "group_id", name="uq_senses_term_group"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    term_id: Mapped[int] = mapped_column(ForeignKey("slang_terms.id", ondelete="CASCADE"))
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"))
    meaning: Mapped[str] = mapped_column(Text)
    register: Mapped[str] = mapped_column(String(16), default="중립")
    polarity: Mapped[int] = mapped_column(SmallInteger, default=0)
    confidence: Mapped[float] = mapped_column(Float, default=0.9)
    relation_hint: Mapped[str | None] = mapped_column(String(16))
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # v2 (ADR-008): 어감·유래·시기, 집단별 사용 비중, 뜻 출처(namuwiki
    nuance: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(Text, default="")
    era: Mapped[str] = mapped_column(String(24), default="")
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    gloss_source: Mapped[str | None] = mapped_column(String(24))
    centroid: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM), nullable=True)
    # ADR-012: 학습 코스 주제 ('회의·소통' 등, 빈 값 = 미분류)
    topic: Mapped[str] = mapped_column(String(24), default="")
    # 시드 뜻 감사(10주차 HAL-003): '' 미판정 · ok · implausible(조회·퀴즈에서 뺌). audit_service
    audit: Mapped[str] = mapped_column(String(16), default="")
    audit_reason: Mapped[str] = mapped_column(Text, default="")

    term: Mapped[SlangTerm] = relationship(back_populates="senses")
    group: Mapped[Group] = relationship()
    equivalents: Mapped[list["Equivalent"]] = relationship(back_populates="sense", cascade="all, delete-orphan")
    examples: Mapped[list["Example"]] = relationship(back_populates="sense", cascade="all, delete-orphan")


class Equivalent(Base):
    __tablename__ = "equivalents"
    id: Mapped[int] = mapped_column(primary_key=True)
    sense_id: Mapped[int] = mapped_column(ForeignKey("senses.id", ondelete="CASCADE"))
    target_group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"))
    phrase: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    adopted_count: Mapped[int] = mapped_column(Integer, default=0)
    verified_level: Mapped[str] = mapped_column(String(10), default="verified")  # verified | auto (검증 통과 LLM 산출)

    sense: Mapped[Sense] = relationship(back_populates="equivalents")
    target_group: Mapped[Group] = relationship()


class Example(Base):
    __tablename__ = "examples"
    id: Mapped[int] = mapped_column(primary_key=True)
    sense_id: Mapped[int] = mapped_column(ForeignKey("senses.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text)
    situation: Mapped[str] = mapped_column(Text, default="")
    speaker_role: Mapped[str | None] = mapped_column(String(20))
    listener_role: Mapped[str | None] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(16), default="seed")
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM), nullable=True)

    sense: Mapped[Sense] = relationship(back_populates="examples")


class Translation(Base):
    __tablename__ = "translations"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str | None] = mapped_column(
        String(64), index=True
    )  # 프로토타입 (본 개발은 user_id / trial_token)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    trial_token: Mapped[str | None] = mapped_column(String(64))
    src_groups: Mapped[list[str]] = mapped_column(ARRAY(Text))
    tgt_groups: Mapped[list[str]] = mapped_column(ARRAY(Text))
    input_mode: Mapped[str] = mapped_column(String(8), default="type")  # type | voice | file
    input_text: Mapped[str | None] = mapped_column(Text, nullable=True)  # 원문 저장 설정이 켜졌을 때만
    output: Mapped[dict[str, Any]] = mapped_column(JSONB)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    gloss_regenerated: Mapped[bool] = mapped_column(Boolean, default=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    src_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id"))
    tgt_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id"))
    matched_term_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    input_hash: Mapped[str | None] = mapped_column(String(64))  # 원문 미저장 시 sha256
    first_token_ms: Mapped[int | None] = mapped_column(Integer)  # 명세 밖: LOS-1 측정용
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Card(Base):
    __tablename__ = "cards"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str | None] = mapped_column(String(64), index=True)  # 프로토타입
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # NULL = 시드 카드(공용)
    kind: Mapped[str] = mapped_column(String(10))  # word | sentence
    front: Mapped[str] = mapped_column(Text)
    meaning: Mapped[str] = mapped_column(Text, default="")
    question: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)  # [{text, correct}]
    explanation: Mapped[str] = mapped_column(Text, default="")
    source_translation_id: Mapped[int | None] = mapped_column(ForeignKey("translations.id", ondelete="SET NULL"))
    # 본 개발 컬럼을 앞당김: 카드 라벨('20대 말 → 50대 말')용
    src_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id"))
    tgt_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id"))
    # POST /cards/{id}/answer '통계만 기록' (본 개발에서는 reviews 테이블)
    correct_count: Mapped[int] = mapped_column(Integer, default=0)
    wrong_count: Mapped[int] = mapped_column(Integer, default=0)
    # 간격 반복 (SM-2 간소화, 6.4)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    interval_days: Mapped[float] = mapped_column(Float, default=0.0)
    ease: Mapped[float] = mapped_column(Float, default=2.3)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    # ADR-012 퀴즈 종류와 정답 뒤 맥락:
    # {quiz, term_id, group, topic, example, situation, nuance, other: {label, meaning}}
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("oauth_provider", "oauth_sub", name="uq_users_oauth"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(String(254))
    password_hash: Mapped[str | None] = mapped_column(Text)
    oauth_provider: Mapped[str | None] = mapped_column(String(16))
    oauth_sub: Mapped[str | None] = mapped_column(String(128))
    nickname: Mapped[str] = mapped_column(String(40))
    my_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id"))
    target_group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id"))
    my_groups: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)  # 명세 밖: 다중 선택
    target_groups: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    level_scores: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    save_original: Mapped[bool] = mapped_column(Boolean, default=False)
    subscription: Mapped[str] = mapped_column(String(16), default="free")
    notify: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=lambda: {"learn": True, "learn_time": "09:00", "transcribe": True, "answer": True}
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    is_team: Mapped[bool] = mapped_column(Boolean, default=False)
    certified: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    suspended_until: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 11주차 피벗(ADR-015): 세그먼트 '' | A(임차인) | B(사업주), 문서 설명 언어·수준 {lang, level}
    segment: Mapped[str] = mapped_column(String(1), default="", server_default="")
    doc_prefs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class TermEmbedding(Base):
    __tablename__ = "term_embeddings"
    term_id: Mapped[int] = mapped_column(ForeignKey("slang_terms.id", ondelete="CASCADE"), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), primary_key=True)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM), nullable=True)


class SavedItem(Base):
    __tablename__ = "saved_items"
    __table_args__ = (UniqueConstraint("user_id", "translation_id", name="uq_saved_user_translation"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    translation_id: Mapped[int] = mapped_column(ForeignKey("translations.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("cards.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    answered_correct: Mapped[bool] = mapped_column(Boolean)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Question(Base):
    __tablename__ = "questions"
    id: Mapped[int] = mapped_column(primary_key=True)
    asker_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # 응답에 노출 금지
    text: Mapped[str] = mapped_column(Text)  # 마스킹 후
    term: Mapped[str | None] = mapped_column(String(120))  # 명세 밖: 채택 시 sense를 만들 표현 (ADR-004)
    target_group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"))
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | answered | adopted | closed
    ai_answer: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ai_confidence: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class QuestionRoute(Base):
    __tablename__ = "question_routes"
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True)
    answerer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    notified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Answer(Base):
    __tablename__ = "answers"
    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    answerer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text)
    adopted: Mapped[bool] = mapped_column(Boolean, default=False)
    adopted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    report_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnswerReport(Base):  # 명세 밖 보조 테이블: 중복 신고 방지
    __tablename__ = "answer_reports"
    answer_id: Mapped[int] = mapped_column(ForeignKey("answers.id", ondelete="CASCADE"), primary_key=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LevelEvent(Base):
    __tablename__ = "level_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"))
    delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(16))  # adopted | reported | verified | certified | reward
    ref_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))  # transcribe | make_cards | embed
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="queued")  # queued | running | done | failed
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # transcribed | answer | routed | adopted | learn | system | deadline | season (ADR-015)
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Text)
    ref: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TermVote(Base):  # 명세 밖 보조 테이블: /admin/verify 2명 일치 (7.3)
    __tablename__ = "term_votes"
    sense_id: Mapped[int] = mapped_column(ForeignKey("senses.id", ondelete="CASCADE"), primary_key=True)
    voter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    vote: Mapped[str] = mapped_column(String(10))  # use | different | unknown
    equivalent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- 말뭉치·채굴 (ADR-008, 마이그레이션 0003) ----------
class CorpusSource(Base):
    __tablename__ = "corpus_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12))  # dataset | crawl | dump | api | file
    license: Mapped[str] = mapped_column(String(80), default="")
    url: Mapped[str] = mapped_column(Text, default="")
    lang: Mapped[str] = mapped_column(String(8), default="ko")
    group_priors: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # {group_code: 사전확률} (가정)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CorpusDoc(Base):
    __tablename__ = "corpus_docs"
    __table_args__ = (UniqueConstraint("source_id", "text_hash", name="uq_corpus_docs_hash"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("corpus_sources.id", ondelete="CASCADE"))
    external_id: Mapped[str | None] = mapped_column(String(80))
    board: Mapped[str | None] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(8), default="post")  # post | comment | row
    text_hash: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(Text)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CorpusSent(Base):
    __tablename__ = "corpus_sents"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    doc_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("corpus_docs.id", ondelete="CASCADE"))
    source_id: Mapped[int] = mapped_column(ForeignKey("corpus_sources.id", ondelete="CASCADE"))
    idx: Mapped[int] = mapped_column(SmallInteger, default=0)
    text: Mapped[str] = mapped_column(Text)
    n_chars: Mapped[int] = mapped_column(SmallInteger)
    term_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    quality: Mapped[float] = mapped_column(Float, default=0.0)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 0004: 렉시콘 탐지를 거친 시각 (NULL = 아직 안 함 → tag_corpus.py 대상)
    tagged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TermCandidate(Base):
    __tablename__ = "term_candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    surface: Mapped[str] = mapped_column(String(120), unique=True)
    lemma: Mapped[str | None] = mapped_column(String(120))
    lang: Mapped[str] = mapped_column(String(8), default="ko")
    freq: Mapped[int] = mapped_column(Integer, default=0)
    freq_by_source: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    glosses: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(12), default="new")  # new | drafted | promoted | rejected
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    term_id: Mapped[int | None] = mapped_column(ForeignKey("slang_terms.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TermStat(Base):
    __tablename__ = "term_stats"
    term_id: Mapped[int] = mapped_column(ForeignKey("slang_terms.id", ondelete="CASCADE"), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("corpus_sources.id", ondelete="CASCADE"), primary_key=True)
    sent_count: Mapped[int] = mapped_column(Integer, default=0)
    doc_count: Mapped[int] = mapped_column(Integer, default=0)
    first_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SenseEvidence(Base):
    __tablename__ = "sense_evidence"
    sense_id: Mapped[int] = mapped_column(ForeignKey("senses.id", ondelete="CASCADE"), primary_key=True)
    sent_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("corpus_sents.id", ondelete="CASCADE"), primary_key=True
    )
    weight: Mapped[float] = mapped_column(Float, default=1.0)


class CollectState(Base):
    __tablename__ = "collect_state"
    source_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    cursor: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LlmKnowledge(Base):
    """지식DB (ADR-010 §5): 사전·말뭉치에 없는 표현을 Claude가 조사한 결과.

    표현 단위로 축적하고, 다음 요청은 여기서 먼저 본다.
    """

    __tablename__ = "llm_knowledge"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)  # 공백 제거·소문자 표현
    surface: Mapped[str] = mapped_column(String(80))
    lang: Mapped[str] = mapped_column(String(8), default="ko")
    known: Mapped[bool] = mapped_column(Boolean, default=False)
    meaning: Mapped[str] = mapped_column(Text, default="")
    nuance: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(Text, default="")
    era: Mapped[str] = mapped_column(String(24), default="")
    register: Mapped[str] = mapped_column(String(16), default="중립")
    polarity: Mapped[int] = mapped_column(SmallInteger, default=0)
    group_hint: Mapped[str] = mapped_column(String(40), default="")
    examples: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # 조사에서 나온 예문 (원문 아님)
    sources: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{"title","url"}]
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    model: Mapped[str] = mapped_column(String(40), default="")
    web_used: Mapped[bool] = mapped_column(Boolean, default=False)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    term_id: Mapped[int | None] = mapped_column(ForeignKey("slang_terms.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- 문서 읽기 (11주차 피벗, ADR-015, 마이그레이션 0008) ----------
class Document(Base):
    """사용자가 넣은 서류 한 건의 '결과'. 원문(text)은 users.save_original=true 일 때만 저장한다."""

    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(24))  # app/docs/types.py 의 code
    type_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    title: Mapped[str] = mapped_column(String(80))  # 유형 + 날짜로 만든 이름 (원문에서 따오지 않는다)
    source: Mapped[str] = mapped_column(String(12), default="paste")  # paste | photo | pdf | voice | sample
    lang: Mapped[str] = mapped_column(String(8), default="ko")
    level: Mapped[str] = mapped_column(String(8), default="easy")
    segment: Mapped[str] = mapped_column(String(1), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    facts: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    checklist: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    warnings: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    # 이 서류에 나온 사전 용어 [{code, count, clause}] — 결과만 남긴다. 문장은 넣지 않는다 (ADR-016)
    terms: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    text: Mapped[str | None] = mapped_column(Text)  # 정규화한 원문 — 원문 저장을 켠 사용자만
    chars: Mapped[int] = mapped_column(Integer, default=0)
    llm_used: Mapped[bool] = mapped_column(Boolean, default=False)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)  # 가상 예시 문서
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocFinding(Base):
    """위험 신호 한 건. quote(원문 발췌)는 원문 저장을 켠 사용자만 — 그 밖에는 서류를 넣은 기기에만 남는다."""

    __tablename__ = "doc_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(8))  # high | mid | low | info
    title: Mapped[str] = mapped_column(Text)
    explain: Mapped[str] = mapped_column(Text, default="")
    ai_note: Mapped[str] = mapped_column(Text, default="")  # LLM이 덧붙인 '이 문서에서는' 한마디
    action: Mapped[str] = mapped_column(Text, default="")
    basis: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    origin: Mapped[str] = mapped_column(String(8), default="rule")  # rule | ai
    expert: Mapped[bool] = mapped_column(Boolean, default=False)
    quote: Mapped[str | None] = mapped_column(Text)
    hl: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [[시작, 끝, 종류]] — 발췌 안의 위치
    more: Mapped[int] = mapped_column(Integer, default=0)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Deadline(Base):
    """기한 카드. 날짜가 어디서 왔는지(provenance)와 근거·확신도를 함께 갖는다 — 출처 없는 기한은 만들지 않는다."""

    __tablename__ = "deadlines"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(120))
    due_date: Mapped[date] = mapped_column(Date, index=True)
    place: Mapped[str] = mapped_column(String(160), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    basis: Mapped[str] = mapped_column(Text, default="")
    provenance: Mapped[str] = mapped_column(String(12))  # sourced | computed | derived | season | user
    expert: Mapped[bool] = mapped_column(Boolean, default=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    quote: Mapped[str | None] = mapped_column(Text)  # 원문 발췌 — 원문 저장을 켠 사용자만
    hl: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    anchor: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # 재계산용 기준일 {key,label,date,days|months|rule}
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 사용자가 원문과 대조해 확인
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snooze_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 스누즈 상태의 주인은 서버
    remind: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Event(Base):
    """MVP2 계측 (알림 반응률·서류 넣기 전환·원문 대조 열람…). 이름과 개수·코드만 — 문서 내용은 넣지 않는다."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    anon: Mapped[str | None] = mapped_column(String(32))  # 비회원: 체험 토큰의 해시 앞부분
    name: Mapped[str] = mapped_column(String(32), index=True)
    props: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
