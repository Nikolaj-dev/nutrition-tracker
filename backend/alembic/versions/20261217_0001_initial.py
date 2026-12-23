"""initial schema

Revision ID: 20261217_0001
Revises:
Create Date: 2026-12-17

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261217_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Создаёт таблицы журнала, настроек и журнала синхронизации."""
    op.create_table(
        "user_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("daily_calorie_target", sa.Integer(), nullable=False),
        sa.Column("maintenance_calories", sa.Integer(), nullable=False),
        sa.Column("daily_water_target_ml", sa.Integer(), nullable=False),
        sa.Column("current_weight_kg", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "nutrition_entries",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_date", sa.Date(), nullable=False),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("item_name", sa.String(length=300), nullable=False),
        sa.Column("amount_text", sa.String(length=200), nullable=False),
        sa.Column("grams_est", sa.Float(), nullable=False),
        sa.Column("calories", sa.Float(), nullable=False),
        sa.Column("protein", sa.Float(), nullable=False),
        sa.Column("fat", sa.Float(), nullable=False),
        sa.Column("carbs", sa.Float(), nullable=False),
        sa.Column("raw_json", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_nutrition_entries_consumed_date", "nutrition_entries", ["consumed_date"])
    op.create_table(
        "sync_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("sync_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("items_processed", sa.Integer(), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    """Удаляет таблицы первой схемы."""
    op.drop_table("sync_logs")
    op.drop_index("ix_nutrition_entries_consumed_date", table_name="nutrition_entries")
    op.drop_table("nutrition_entries")
    op.drop_table("user_settings")
