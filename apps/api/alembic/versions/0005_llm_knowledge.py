"""지식DB llm_knowledge (ADR-010 §5): 사전·말뭉치에 없는 표현의 Claude 조사 결과 축적

Revision ID: 0005_knowledge
Revises: 0004_mining
Create Date: 2026-10-18
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0005_knowledge"
down_revision = "0004_mining"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_knowledge",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key", sa.String(80), nullable=False, unique=True),
        sa.Column("surface", sa.String(80), nullable=False),
        sa.Column("lang", sa.String(8), nullable=False, server_default="ko"),
        sa.Column("known", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("meaning", sa.Text, nullable=False, server_default=""),
        sa.Column("nuance", sa.Text, nullable=False, server_default=""),
        sa.Column("origin", sa.Text, nullable=False, server_default=""),
        sa.Column("era", sa.String(24), nullable=False, server_default=""),
        sa.Column("register", sa.String(16), nullable=False, server_default="중립"),
        sa.Column("polarity", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("group_hint", sa.String(40), nullable=False, server_default=""),
        sa.Column("examples", pg.JSONB, nullable=False, server_default="[]"),
        sa.Column("sources", pg.JSONB, nullable=False, server_default="[]"),
        sa.Column("confidence", sa.Float, nullable=False, server_default="0"),
        sa.Column("model", sa.String(40), nullable=False, server_default=""),
        sa.Column("web_used", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("hits", sa.Integer, nullable=False, server_default="0"),
        sa.Column("term_id", sa.Integer, sa.ForeignKey("slang_terms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_llm_knowledge_known_conf", "llm_knowledge", ["known", sa.text("confidence DESC")])


def downgrade() -> None:
    op.drop_table("llm_knowledge")
