"""본 개발 스키마: 사용자·인증, 커뮤니티·레벨, 작업·알림, 간격 반복, 단어 임베딩 (개발명세서 4장)

Revision ID: 0002_full
Revises: 0001_init
Create Date: 2026-10-16

7테이블(프로토타입)에 본 개발 테이블 11개 + 보조 2개(answer_reports, term_votes)를 더한다.
기존 컬럼은 지우지 않는다 (프로토타입 데이터 보존, 하위 호환).
"""

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql as pg

from alembic import op
from app.settings import get_settings

revision = "0002_full"
down_revision = "0001_init"
branch_labels = None
depends_on = None

JSONB = pg.JSONB
ARR = pg.ARRAY(sa.Text)
NOW = sa.func.now()


def upgrade() -> None:
    dim = get_settings().EMBED_DIM

    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("password_hash", sa.Text, nullable=True),
        sa.Column("oauth_provider", sa.String(16), nullable=True),
        sa.Column("oauth_sub", sa.String(128), nullable=True),
        sa.Column("nickname", sa.String(40), nullable=False),
        sa.Column("my_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=True),
        sa.Column("target_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=True),
        # 화면은 다중 선택(조직 여러 개)이라 코드 배열도 둔다. *_group_id는 대표 집단
        sa.Column("my_groups", ARR, nullable=False, server_default="{}"),
        sa.Column("target_groups", ARR, nullable=False, server_default="{}"),
        sa.Column("level_scores", JSONB, nullable=False, server_default="{}"),
        sa.Column("save_original", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("subscription", sa.String(16), nullable=False, server_default="free"),
        sa.Column(
            "notify",
            JSONB,
            nullable=False,
            server_default='{"learn": true, "learn_time": "09:00", "transcribe": true, "answer": true}',
        ),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("token_version", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_team", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("certified", JSONB, nullable=False, server_default="{}"),  # {group_code: iso} 첫 채택 시각
        sa.Column("suspended_until", JSONB, nullable=False, server_default="{}"),  # {group_code: iso}
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("oauth_provider", "oauth_sub", name="uq_users_oauth"),
    )
    op.create_index("ix_users_email", "users", [sa.text("lower(email)")], unique=True)

    op.add_column("groups", sa.Column("parent_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=True))

    op.add_column("slang_terms", sa.Column("lang", sa.String(8), nullable=False, server_default="ko"))

    op.add_column("senses", sa.Column("relation_hint", sa.String(16), nullable=True))
    op.add_column("senses", sa.Column("evidence_count", sa.Integer, nullable=False, server_default="0"))
    op.add_column("senses", sa.Column("verified_by", sa.Integer, sa.ForeignKey("users.id"), nullable=True))
    op.add_column("senses", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("equivalents", sa.Column("note", sa.Text, nullable=True))
    op.add_column("equivalents", sa.Column("adopted_count", sa.Integer, nullable=False, server_default="0"))

    op.add_column("examples", sa.Column("speaker_role", sa.String(20), nullable=True))
    op.add_column("examples", sa.Column("listener_role", sa.String(20), nullable=True))
    op.add_column("examples", sa.Column("source", sa.String(16), nullable=False, server_default="seed"))

    op.create_table(
        "term_embeddings",
        sa.Column("term_id", sa.Integer, sa.ForeignKey("slang_terms.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("group_id", sa.Integer, sa.ForeignKey("groups.id"), primary_key=True),
        sa.Column("embedding", Vector(dim), nullable=True),
    )
    op.execute("CREATE INDEX ix_term_embeddings_embedding ON term_embeddings USING hnsw (embedding vector_cosine_ops)")

    op.alter_column("translations", "device_id", existing_type=sa.String(64), nullable=True)
    op.add_column(
        "translations", sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    )
    op.add_column("translations", sa.Column("trial_token", sa.String(64), nullable=True))
    op.add_column("translations", sa.Column("src_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=True))
    op.add_column("translations", sa.Column("tgt_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=True))
    op.add_column(
        "translations", sa.Column("matched_term_ids", pg.ARRAY(sa.Integer), nullable=False, server_default="{}")
    )
    op.add_column("translations", sa.Column("tokens_in", sa.Integer, nullable=False, server_default="0"))
    op.add_column("translations", sa.Column("tokens_out", sa.Integer, nullable=False, server_default="0"))
    op.add_column("translations", sa.Column("input_hash", sa.String(64), nullable=True))
    op.add_column("translations", sa.Column("first_token_ms", sa.Integer, nullable=True))
    op.create_index("ix_translations_user_created", "translations", ["user_id", sa.text("created_at DESC")])
    op.create_index("ix_translations_trial", "translations", ["trial_token"])

    op.create_table(
        "saved_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("translation_id", sa.Integer, sa.ForeignKey("translations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("user_id", "translation_id", name="uq_saved_user_translation"),
    )

    op.add_column(
        "cards", sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    )
    op.add_column("cards", sa.Column("due_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False))
    op.add_column("cards", sa.Column("interval_days", sa.Float, nullable=False, server_default="0"))
    op.add_column("cards", sa.Column("ease", sa.Float, nullable=False, server_default="2.3"))
    op.add_column("cards", sa.Column("lapses", sa.Integer, nullable=False, server_default="0"))
    op.create_index("ix_cards_user_due", "cards", ["user_id", "due_at"])

    op.create_table(
        "reviews",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("card_id", sa.Integer, sa.ForeignKey("cards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("answered_correct", sa.Boolean, nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_reviews_user_time", "reviews", ["user_id", "answered_at"])

    op.create_table(
        "questions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("asker_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("text", sa.Text, nullable=False),  # 마스킹 후
        sa.Column("term", sa.String(120), nullable=True),  # 질문 대상 표현 (ADR-004)
        sa.Column("target_group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column("ai_answer", JSONB, nullable=True),
        sa.Column("ai_confidence", sa.Float, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_questions_target_status", "questions", ["target_group_id", "status"])
    op.create_table(
        "question_routes",
        sa.Column("question_id", sa.Integer, sa.ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("answerer_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "answers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("question_id", sa.Integer, sa.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("answerer_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("adopted", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("adopted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("report_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_answers_question", "answers", ["question_id"])
    op.create_table(  # 보조: 같은 사람이 같은 답을 여러 번 신고하지 못하게
        "answer_reports",
        sa.Column("answer_id", sa.Integer, sa.ForeignKey("answers.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("reporter_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("reason", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_table(
        "level_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("group_id", sa.Integer, sa.ForeignKey("groups.id"), nullable=False),
        sa.Column("delta", sa.Integer, nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),  # adopted | reported | verified | certified | reward
        sa.Column("ref_id", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_level_events_user_group", "level_events", ["user_id", "group_id"])
    op.create_table(
        "settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", JSONB, nullable=False),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(16), nullable=False),  # transcribe | make_cards | embed
        sa.Column("payload", JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("result", JSONB, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("ref", JSONB, nullable=False, server_default="{}"),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_notifications_user", "notifications", ["user_id", sa.text("created_at DESC")])
    op.create_table(  # 보조: /admin/verify — 같은 집단 2명 일치 시 verified (7.3)
        "term_votes",
        sa.Column("sense_id", sa.Integer, sa.ForeignKey("senses.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("voter_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("vote", sa.String(10), nullable=False),  # use | different | unknown
        sa.Column("equivalent", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("term_votes")
    op.drop_index("ix_notifications_user", table_name="notifications")
    op.drop_table("notifications")
    op.drop_table("jobs")
    op.drop_table("settings")
    op.drop_index("ix_level_events_user_group", table_name="level_events")
    op.drop_table("level_events")
    op.drop_table("answer_reports")
    op.drop_index("ix_answers_question", table_name="answers")
    op.drop_table("answers")
    op.drop_table("question_routes")
    op.drop_index("ix_questions_target_status", table_name="questions")
    op.drop_table("questions")
    op.drop_index("ix_reviews_user_time", table_name="reviews")
    op.drop_table("reviews")
    op.drop_index("ix_cards_user_due", table_name="cards")
    for c in ("lapses", "ease", "interval_days", "due_at", "user_id"):
        op.drop_column("cards", c)
    op.drop_table("saved_items")
    op.drop_index("ix_translations_trial", table_name="translations")
    op.drop_index("ix_translations_user_created", table_name="translations")
    for c in (
        "first_token_ms",
        "input_hash",
        "tokens_out",
        "tokens_in",
        "matched_term_ids",
        "tgt_group_id",
        "src_group_id",
        "trial_token",
        "user_id",
    ):
        op.drop_column("translations", c)
    op.execute("UPDATE translations SET device_id = 'unknown' WHERE device_id IS NULL")
    op.alter_column("translations", "device_id", existing_type=sa.String(64), nullable=False)
    op.drop_table("term_embeddings")
    for c in ("source", "listener_role", "speaker_role"):
        op.drop_column("examples", c)
    for c in ("adopted_count", "note"):
        op.drop_column("equivalents", c)
    for c in ("verified_at", "verified_by", "evidence_count", "relation_hint"):
        op.drop_column("senses", c)
    op.drop_column("slang_terms", "lang")
    op.drop_column("groups", "parent_id")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
