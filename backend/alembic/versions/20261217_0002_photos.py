"""food photos cached from drive

Revision ID: 20261217_0002
Revises: 20261217_0001
Create Date: 2026-12-17

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261217_0002"
down_revision: Union[str, Sequence[str], None] = "20261217_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Добавляет прежнее хранение фото еды с Drive."""
    op.add_column("nutrition_entries", sa.Column("photo_file_id", sa.String(length=128), nullable=True))
    op.create_table(
        "food_photos",
        sa.Column("file_id", sa.String(length=128), primary_key=True),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    """Убирает прежнее хранение фото еды."""
    op.drop_table("food_photos")
    op.drop_column("nutrition_entries", "photo_file_id")
