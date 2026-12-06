"""시드 뜻 감사 (10주차 테스트 보고서 TC-INT-HAL-003): senses.audit / audit_reason

Revision ID: 0007_seed_audit
Revises: 0006_learn_content
Create Date: 2026-11-08
"""

import sqlalchemy as sa

from alembic import op

revision = "0007_seed_audit"
down_revision = "0006_learn_content"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # '' = 아직 안 봄 · ok = 그럴듯함 · implausible = 표현·조직 맥락과 맞지 않는 뜻 (조회·퀴즈 풀에서 뺀다)
    op.add_column("senses", sa.Column("audit", sa.String(16), nullable=False, server_default=""))
    op.add_column("senses", sa.Column("audit_reason", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("senses", "audit_reason")
    op.drop_column("senses", "audit")
