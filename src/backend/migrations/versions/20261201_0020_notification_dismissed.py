"""notifications.dismissed_at: a user can clear notifications from the list

The row stays (soft delete): the worker looks for earlier notifications to avoid sending the same reminder twice
(expiring token, reconnect needed, update available), so deleting rows would bring them back.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-01 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("notifications", "dismissed_at")
