"""서류 용어 (ADR-016): documents.terms — 서류에 나온 사전 용어의 코드·횟수·조항 (문장은 저장하지 않는다)

Revision ID: 0009_doc_terms
Revises: 0008_docs_deadlines
Create Date: 2026-11-26
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0009_doc_terms"
down_revision = "0008_docs_deadlines"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("terms", JSONB, nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("documents", "terms")
