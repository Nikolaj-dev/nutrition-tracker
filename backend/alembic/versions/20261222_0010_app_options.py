"""server-wide switches: proxy mode for Gemini and Telegram

Revision ID: 20261222_0010
Revises: 20261222_0009
Create Date: 2026-12-22

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261222_0010"
down_revision: Union[str, Sequence[str], None] = "20261222_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Добавляет серверный переключатель режима прокси."""
    op.create_table(
        "app_options",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    """Удаляет таблицу серверных переключателей."""
    op.drop_table("app_options")
