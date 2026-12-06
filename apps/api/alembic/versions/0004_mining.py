"""채굴(ADR-008 3.2) 보조: corpus_sents.tagged_at + 부분 인덱스 2개

Revision ID: 0004_mining
Revises: 0003_corpus
Create Date: 2026-10-17

- tagged_at: 렉시콘 탐지(Spot)를 거친 시각. NULL이면 아직 안 한 문장 → tag_corpus.py가 id 순으로 집어 간다.
  (collect_state 커서 대신 컬럼을 쓴 이유: 수집기가 동시에 넣는 문장은 id 순서로 커밋되지 않아 커서가 건너뛸 수 있다.)
- ix_corpus_sents_untagged: tagged_at IS NULL 인 행만 — 100만 행에서도 다음 배치를 바로 찾기 위해.
- ix_corpus_sents_need_embed: 표현이 들었는데(term_ids 비지 않음) 임베딩이 없는 행 — 용량 상한 뒤 재개용.
데이터는 바꾸지 않는다. 수집기는 tagged_at 을 넣지 않아도 된다(NULL 기본).
"""

import sqlalchemy as sa

from alembic import op

revision = "0004_mining"
down_revision = "0003_corpus"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("corpus_sents", sa.Column("tagged_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("CREATE INDEX ix_corpus_sents_untagged ON corpus_sents (id) WHERE tagged_at IS NULL")
    op.execute(
        "CREATE INDEX ix_corpus_sents_need_embed ON corpus_sents (id) "
        "WHERE embedding IS NULL AND cardinality(term_ids) > 0"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_corpus_sents_need_embed")
    op.execute("DROP INDEX IF EXISTS ix_corpus_sents_untagged")
    op.drop_column("corpus_sents", "tagged_at")
