"""Ideas may omit LinkedIn account until promote (#86 / prompt 56).

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "posts",
        "account_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )


def downgrade() -> None:
    # Ideas without an account cannot round-trip; refuse rather than invent accounts.
    conn = op.get_bind()
    orphan = conn.execute(sa.text("SELECT COUNT(*) FROM posts WHERE account_id IS NULL")).scalar()
    if orphan:
        raise RuntimeError(f"cannot downgrade 0023: {orphan} posts have no account_id")
    op.alter_column(
        "posts",
        "account_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
