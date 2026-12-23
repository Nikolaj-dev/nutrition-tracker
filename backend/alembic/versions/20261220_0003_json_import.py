"""json import, water, weight, presets; drop drive photos

Revision ID: 20261220_0003
Revises: 20261217_0002
Create Date: 2026-12-20

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20261220_0003"
down_revision: Union[str, Sequence[str], None] = "20261217_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SETTINGS_COLUMNS = (
    ("calorie_corridor_min", 1900),
    ("protein_target_g", 130),
    ("fat_target_g", 65),
    ("carbs_target_g", 210),
    ("fiber_target_g", 30),
)


def upgrade() -> None:
    """Добавляет импорт JSON, воду, вес и пресеты и убирает старые фото."""
    op.drop_table("food_photos")
    op.drop_column("nutrition_entries", "photo_file_id")
    op.add_column("nutrition_entries", sa.Column("calories_dev", sa.Float(), nullable=False, server_default="0"))
    op.add_column("nutrition_entries", sa.Column("fiber", sa.Float(), nullable=False, server_default="0"))
    for name, default in SETTINGS_COLUMNS:
        op.add_column("user_settings", sa.Column(name, sa.Integer(), nullable=False, server_default=str(default)))
    op.create_table(
        "water_logs",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("extra_ml", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "weight_logs",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("weight_kg", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "presets",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("amount_text", sa.String(length=200), nullable=False),
        sa.Column("grams_est", sa.Float(), nullable=False),
        sa.Column("calories", sa.Float(), nullable=False),
        sa.Column("calories_dev", sa.Float(), nullable=False),
        sa.Column("protein", sa.Float(), nullable=False),
        sa.Column("fat", sa.Float(), nullable=False),
        sa.Column("carbs", sa.Float(), nullable=False),
        sa.Column("fiber", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    """Возвращает схему до импорта JSON, воды, веса и пресетов."""
    op.drop_table("presets")
    op.drop_table("weight_logs")
    op.drop_table("water_logs")
    for name, _ in SETTINGS_COLUMNS:
        op.drop_column("user_settings", name)
    op.drop_column("nutrition_entries", "fiber")
    op.drop_column("nutrition_entries", "calories_dev")
    op.add_column("nutrition_entries", sa.Column("photo_file_id", sa.String(length=128), nullable=True))
    op.create_table(
        "food_photos",
        sa.Column("file_id", sa.String(length=128), primary_key=True),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
