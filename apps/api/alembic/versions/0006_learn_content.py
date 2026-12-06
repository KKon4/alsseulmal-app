"""학습 콘텐츠 (ADR-012): senses.topic(코스 주제) + cards.extra(퀴즈 종류·맥락)

Revision ID: 0006_learn_content
Revises: 0005_knowledge
Create Date: 2026-11-01
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "0006_learn_content"
down_revision = "0005_knowledge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("senses", sa.Column("topic", sa.String(24), nullable=False, server_default=""))
    op.create_index("ix_senses_group_topic", "senses", ["group_id", "topic"])
    # 퀴즈 종류(meaning·reverse·cloze·contrast·phrase·vibe·scene)와 정답 뒤 보여 줄 맥락(예문·상황·어감·다른 데서는)
    op.add_column("cards", sa.Column("extra", pg.JSONB, nullable=True))


def downgrade() -> None:
    op.drop_column("cards", "extra")
    op.drop_index("ix_senses_group_topic", table_name="senses")
    op.drop_column("senses", "topic")
