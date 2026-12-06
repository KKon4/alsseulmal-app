"""초기 스키마: 확장 2개(vector, pg_trgm) + 7테이블

Revision ID: 0001_init
Revises:
Create Date: 2026-10-16
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op
from app.settings import get_settings

revision = "0001_init"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    dim = get_settings().EMBED_DIM  # API 임베딩 1536, 로컬 e5-small 384
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "groups",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("axis", sa.String(8), nullable=False),
        sa.Column("code", sa.String(40), nullable=False, unique=True),
        sa.Column("label", sa.String(60), nullable=False),
        sa.Column("style", sa.Text, nullable=False, server_default=""),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_table(
        "translations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("device_id", sa.String(64), nullable=False, index=True),
        sa.Column("src_groups", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("tgt_groups", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("input_mode", sa.String(8), nullable=False, server_default="type"),
        sa.Column("input_text", sa.Text, nullable=True),
        sa.Column("output", postgresql.JSONB, nullable=False),
        sa.Column("confidence", sa.Float, nullable=False, server_default="0"),
        sa.Column("gloss_regenerated", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("latency_ms", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "slang_terms",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("surface", sa.String(120), nullable=False),
        sa.Column("variants", postgresql.ARRAY(sa.Text), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="seed"),
        sa.Column("source", sa.String(16), nullable=False, server_default="seed"),
        sa.Column(
            "source_translation_id", sa.Integer, sa.ForeignKey("translations.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_slang_terms_surface", "slang_terms", ["surface"], unique=True)
    op.execute("CREATE INDEX ix_slang_terms_variants ON slang_terms USING gin (variants)")
    op.execute("CREATE INDEX ix_slang_terms_surface_trgm ON slang_terms USING gin (surface gin_trgm_ops)")

    op.create_table(
        "senses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("term_id", sa.Integer, sa.ForeignKey("slang_terms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=False),
        sa.Column("meaning", sa.Text, nullable=False),
        sa.Column("register", sa.String(16), nullable=False, server_default="중립"),
        sa.Column("polarity", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("confidence", sa.Float, nullable=False, server_default="0.9"),
        sa.UniqueConstraint("term_id", "group_id", name="uq_senses_term_group"),
    )
    op.create_table(
        "equivalents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sense_id", sa.Integer, sa.ForeignKey("senses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=False),
        sa.Column("phrase", sa.Text, nullable=False),
    )
    op.create_index("ix_equivalents_sense", "equivalents", ["sense_id"])
    op.create_table(
        "examples",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sense_id", sa.Integer, sa.ForeignKey("senses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("situation", sa.Text, nullable=False, server_default=""),
        sa.Column("embedding", Vector(dim), nullable=True),
    )
    op.create_index("ix_examples_sense", "examples", ["sense_id"])
    op.execute("CREATE INDEX ix_examples_embedding ON examples USING hnsw (embedding vector_cosine_ops)")

    op.create_table(
        "cards",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("device_id", sa.String(64), nullable=True, index=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("front", sa.Text, nullable=False),
        sa.Column("meaning", sa.Text, nullable=False, server_default=""),
        sa.Column("question", sa.Text, nullable=False, server_default=""),
        sa.Column("options", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("explanation", sa.Text, nullable=False, server_default=""),
        sa.Column(
            "source_translation_id", sa.Integer, sa.ForeignKey("translations.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("src_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=True),
        sa.Column("tgt_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=True),
        sa.Column("correct_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("wrong_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("cards")
    op.drop_table("examples")
    op.drop_table("equivalents")
    op.drop_table("senses")
    op.drop_table("slang_terms")
    op.drop_table("translations")
    op.drop_table("groups")
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
    op.execute("DROP EXTENSION IF EXISTS vector")
