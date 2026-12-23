"""water content per entry; product photos become 2D illustrations

Revision ID: 20261221_0007
Revises: 20261220_0006
Create Date: 2026-12-21

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261221_0007"
down_revision: Union[str, Sequence[str], None] = "20261220_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Добавляет воду в порции и переводит картинки продуктов на иконки."""
    op.add_column("nutrition_entries", sa.Column("water_ml", sa.Float(), nullable=False, server_default="0"))
    op.execute(
        "UPDATE nutrition_entries SET water_ml = round(greatest(0, grams_est - (protein + fat + carbs + fiber))::numeric, 1) "
        "WHERE entry_type = 'drink'"
    )
    op.add_column("presets", sa.Column("water_ml", sa.Float(), nullable=True))
    op.alter_column("products", "wiki_title", new_column_name="image_ref")
    op.execute(
        "UPDATE products SET image = NULL, image_type = '', image_source = '', image_ref = '', image_checked_at = NULL "
        "WHERE image_source = 'wiki'"
    )


def downgrade() -> None:
    """Убирает воду порции и возвращает прежнее имя поля иконки."""
    op.alter_column("products", "image_ref", new_column_name="wiki_title")
    op.drop_column("presets", "water_ml")
    op.drop_column("nutrition_entries", "water_ml")
