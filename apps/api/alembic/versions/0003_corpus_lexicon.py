"""말뭉치·렉시콘 v2 (ADR-008): corpus_sources/docs/sents, term_candidates, term_stats, sense_evidence, collect_state
+ slang_terms.lemma/pos/usage, senses.nuance/origin/era/usage/centroid, equivalents.verified_level

Revision ID: 0003_corpus
Revises: 0002_full
Create Date: 2026-10-17

기존 테이블·컬럼은 지우지 않는다. 임베딩 차원은 EMBED_DIM(0001·0002와 동일).
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.settings import get_settings

revision = "0003_corpus"
down_revision = "0002_full"
branch_labels = None
depends_on = None

JSONB = pg.JSONB
NOW = sa.func.now()


def upgrade() -> None:
    dim = get_settings().EMBED_DIM

    # ---- 렉시콘 확장 ----
    op.add_column("slang_terms", sa.Column("lemma", sa.String(120), nullable=True))  # '찢었다' → '찢다'
    op.add_column("slang_terms", sa.Column("pos", sa.String(12), nullable=True))  # 명사|동사|형용사|부사|감탄사|구
    # {group_code: 비중 0~1} — 출처별 빈도 × 출처의 집단 사전확률. 탐지는 전 집단, 선택에서 가중 (ADR-008 2장)
    op.add_column("slang_terms", sa.Column("usage", JSONB, nullable=False, server_default="{}"))
    op.add_column("slang_terms", sa.Column("freq", sa.Integer, nullable=False, server_default="0"))  # 말뭉치 문장 수
    op.create_index("ix_slang_terms_lemma", "slang_terms", ["lemma"])
    op.create_index("ix_slang_terms_status", "slang_terms", ["status"])

    op.add_column("senses", sa.Column("nuance", sa.Text, nullable=False, server_default=""))  # 어감·쓰임새 한 줄
    op.add_column("senses", sa.Column("origin", sa.Text, nullable=False, server_default=""))  # 유래
    op.add_column("senses", sa.Column("era", sa.String(24), nullable=False, server_default=""))  # '2023~' 등
    op.add_column("senses", sa.Column("usage", JSONB, nullable=False, server_default="{}"))
    op.add_column(
        "senses", sa.Column("gloss_source", sa.String(24), nullable=True)
    )  # namuwiki|wiktionary|urimalsaem|llm|seed
    op.add_column("senses", sa.Column("centroid", Vector(dim), nullable=True))  # 증거 문장 임베딩 평균 (다의어 선택용)

    # 'auto' = 검증을 통과한 LLM 산출 등가 표현(참고 등급). 사람 검증·시드는 'verified'
    op.add_column("equivalents", sa.Column("verified_level", sa.String(10), nullable=False, server_default="verified"))

    # ---- 말뭉치 ----
    op.create_table(
        "corpus_sources",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.String(40), nullable=False, unique=True),  # clien_park, dcinside_hit, hf_kcbert …
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),  # dataset | crawl | dump | api | file
        sa.Column("license", sa.String(80), nullable=False, server_default=""),
        sa.Column("url", sa.Text, nullable=False, server_default=""),
        sa.Column("lang", sa.String(8), nullable=False, server_default="ko"),
        # {group_code: 사전확률} — 이 출처 글을 쓰는 사람의 집단 분포 '가정' (편향 있음, ADR-008 5장)
        sa.Column("group_priors", JSONB, nullable=False, server_default="{}"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_table(
        "corpus_docs",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("corpus_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_id", sa.String(80), nullable=True),  # 글 번호·댓글 id 등 (출처 안에서만 의미)
        sa.Column("board", sa.String(60), nullable=True),  # 갤러리·게시판
        sa.Column("kind", sa.String(8), nullable=False, server_default="post"),  # post | comment | row
        sa.Column("text_hash", sa.String(40), nullable=False),  # sha1(정규화 본문) — 중복 제거
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("meta", JSONB, nullable=False, server_default="{}"),  # 제목 등 비식별 메타만
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("source_id", "text_hash", name="uq_corpus_docs_hash"),
    )
    op.create_index("ix_corpus_docs_source_posted", "corpus_docs", ["source_id", "posted_at"])
    op.create_table(
        "corpus_sents",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("doc_id", sa.BigInteger, sa.ForeignKey("corpus_docs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("corpus_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idx", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("n_chars", sa.SmallInteger, nullable=False),
        # 탐지된 렉시콘 표현 id — Slang이 든 문장만 임베딩·RAG 대상 (ADR-008 3.2-4)
        sa.Column("term_ids", pg.ARRAY(sa.Integer), nullable=False, server_default="{}"),
        sa.Column("quality", sa.Float, nullable=False, server_default="0"),  # 0~1 (길이·한글 비율·중복 글자 등)
        sa.Column("embedding", Vector(dim), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_corpus_sents_source", "corpus_sents", ["source_id"])
    op.execute("CREATE INDEX ix_corpus_sents_term_ids ON corpus_sents USING gin (term_ids)")
    op.execute("CREATE INDEX ix_corpus_sents_text_trgm ON corpus_sents USING gin (text gin_trgm_ops)")
    op.execute(
        "CREATE INDEX ix_corpus_sents_embedding ON corpus_sents USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )

    # ---- 채굴 ----
    op.create_table(
        "term_candidates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("surface", sa.String(120), nullable=False, unique=True),
        sa.Column("lemma", sa.String(120), nullable=True),
        sa.Column("lang", sa.String(8), nullable=False, server_default="ko"),
        sa.Column("freq", sa.Integer, nullable=False, server_default="0"),
        sa.Column("freq_by_source", JSONB, nullable=False, server_default="{}"),  # {source_code: n}
        sa.Column("usage", JSONB, nullable=False, server_default="{}"),  # {group_code: 비중}
        # [{"source": "namuwiki", "title": …, "gloss": …, "url": …}] 참고 사전에서 찾은 뜻
        sa.Column("glosses", JSONB, nullable=False, server_default="[]"),
        sa.Column("evidence", JSONB, nullable=False, server_default="[]"),  # [{"sent_id":…, "text":…}] 최대 5
        sa.Column("score", sa.Float, nullable=False, server_default="0"),
        sa.Column("status", sa.String(12), nullable=False, server_default="new"),  # new|drafted|promoted|rejected
        sa.Column("draft", JSONB, nullable=True),  # LLM 초안 {meaning, register, polarity, variants, nuance, …}
        sa.Column("term_id", sa.Integer, sa.ForeignKey("slang_terms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reason", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_term_candidates_status_score", "term_candidates", ["status", sa.text("score DESC")])
    op.create_table(
        "term_stats",
        sa.Column("term_id", sa.Integer, sa.ForeignKey("slang_terms.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("source_id", sa.Integer, sa.ForeignKey("corpus_sources.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sent_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("doc_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "sense_evidence",
        sa.Column("sense_id", sa.Integer, sa.ForeignKey("senses.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sent_id", sa.BigInteger, sa.ForeignKey("corpus_sents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("weight", sa.Float, nullable=False, server_default="1"),
    )
    # 수집기 재개 지점 (출처별 커서: 마지막 글 번호, 샤드 번호 등)
    op.create_table(
        "collect_state",
        sa.Column("source_code", sa.String(40), primary_key=True),
        sa.Column("cursor", JSONB, nullable=False, server_default="{}"),
        sa.Column("stats", JSONB, nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )


def downgrade() -> None:
    for t in (
        "collect_state",
        "sense_evidence",
        "term_stats",
        "term_candidates",
        "corpus_sents",
        "corpus_docs",
        "corpus_sources",
    ):
        op.drop_table(t)
    op.drop_column("equivalents", "verified_level")
    for c in ("centroid", "gloss_source", "usage", "era", "origin", "nuance"):
        op.drop_column("senses", c)
    op.drop_index("ix_slang_terms_status", "slang_terms")
    op.drop_index("ix_slang_terms_lemma", "slang_terms")
    for c in ("freq", "usage", "pos", "lemma"):
        op.drop_column("slang_terms", c)
