"""Idea backlog (#86): topic/format fields; status value \"idea\" is allowed (varchar).

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # posts.status is varchar (native_enum=False); \"idea\" needs no ALTER TYPE.
    # Topic/format tags apply while the post is an idea (cleared or kept when promoted).
    op.add_column("posts", sa.Column("idea_topic", sa.String(length=80), nullable=True))
    op.add_column("posts", sa.Column("idea_format", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("posts", "idea_format")
    op.drop_column("posts", "idea_topic")
