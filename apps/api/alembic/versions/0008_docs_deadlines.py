"""11주차 피벗 — 문서 읽기 (ADR-015): documents · doc_findings · deadlines · events, users.segment / doc_prefs

Revision ID: 0008_docs_deadlines
Revises: 0007_seed_audit
Create Date: 2026-11-25
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0008_docs_deadlines"
down_revision = "0007_seed_audit"
branch_labels = None
depends_on = None

_now = sa.text("now()")


def upgrade() -> None:
    op.add_column("users", sa.Column("segment", sa.String(1), nullable=False, server_default=""))
    op.add_column("users", sa.Column("doc_prefs", JSONB, nullable=False, server_default="{}"))

    op.create_table(
        "documents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("doc_type", sa.String(24), nullable=False),
        sa.Column("type_confidence", sa.Float, nullable=False, server_default="0"),
        sa.Column("title", sa.String(80), nullable=False),
        sa.Column("source", sa.String(12), nullable=False, server_default="paste"),
        sa.Column("lang", sa.String(8), nullable=False, server_default="ko"),
        sa.Column("level", sa.String(8), nullable=False, server_default="easy"),
        sa.Column("segment", sa.String(1), nullable=False, server_default=""),
        sa.Column("summary", sa.Text, nullable=False, server_default=""),
        sa.Column("facts", JSONB, nullable=False, server_default="[]"),
        sa.Column("checklist", JSONB, nullable=False, server_default="[]"),
        sa.Column("warnings", JSONB, nullable=False, server_default="[]"),
        sa.Column("text", sa.Text),  # 원문 — users.save_original=true 일 때만 채운다
        sa.Column("chars", sa.Integer, nullable=False, server_default="0"),
        sa.Column("llm_used", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("sample", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=_now),
    )
    op.create_index("ix_documents_user_id", "documents", ["user_id"])

    op.create_table(
        "doc_findings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("document_id", sa.Integer, sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("explain", sa.Text, nullable=False, server_default=""),
        sa.Column("ai_note", sa.Text, nullable=False, server_default=""),
        sa.Column("action", sa.Text, nullable=False, server_default=""),
        sa.Column("basis", sa.Text, nullable=False, server_default=""),
        sa.Column("confidence", sa.Float, nullable=False, server_default="0"),
        sa.Column("origin", sa.String(8), nullable=False, server_default="rule"),
        sa.Column("expert", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("quote", sa.Text),  # 원문 발췌 — 원문 저장을 켠 사용자만
        sa.Column("hl", JSONB, nullable=False, server_default="[]"),
        sa.Column("more", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_index("ix_doc_findings_document_id", "doc_findings", ["document_id"])

    op.create_table(
        "deadlines",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.Integer, sa.ForeignKey("documents.id", ondelete="CASCADE")),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("due_date", sa.Date, nullable=False),
        sa.Column("place", sa.String(160), nullable=False, server_default=""),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("basis", sa.Text, nullable=False, server_default=""),
        sa.Column("provenance", sa.String(12), nullable=False),
        sa.Column("expert", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("confidence", sa.Float, nullable=False, server_default="0"),
        sa.Column("quote", sa.Text),
        sa.Column("hl", JSONB, nullable=False, server_default="[]"),
        sa.Column("anchor", JSONB),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("done_at", sa.DateTime(timezone=True)),
        sa.Column("snooze_until", sa.DateTime(timezone=True)),
        sa.Column("remind", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_now),
    )
    op.create_index("ix_deadlines_user_id", "deadlines", ["user_id"])
    op.create_index("ix_deadlines_document_id", "deadlines", ["document_id"])
    op.create_index("ix_deadlines_due_date", "deadlines", ["due_date"])

    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("anon", sa.String(32)),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("props", JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_now),
    )
    op.create_index("ix_events_user_id", "events", ["user_id"])
    op.create_index("ix_events_name", "events", ["name"])
    op.create_index("ix_events_created_at", "events", ["created_at"])


def downgrade() -> None:
    op.drop_table("events")
    op.drop_table("deadlines")
    op.drop_table("doc_findings")
    op.drop_table("documents")
    op.drop_column("users", "doc_prefs")
    op.drop_column("users", "segment")
