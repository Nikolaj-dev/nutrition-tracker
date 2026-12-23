"""product catalogue: one card per product, aliases and photos

Revision ID: 20261220_0006
Revises: 20261220_0005
Create Date: 2026-12-20

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "20261220_0006"
down_revision: Union[str, Sequence[str], None] = "20261220_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Добавляет каталог продуктов с синонимами и картинками."""
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=300), nullable=False, unique=True),
        sa.Column("key", sa.String(length=300), nullable=False, unique=True),
        sa.Column("entry_type", sa.String(length=16), nullable=False, server_default="food"),
        sa.Column("aliases", JSONB(), nullable=False, server_default="[]"),
        sa.Column("wiki_title", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("image", sa.LargeBinary(), nullable=True),
        sa.Column("image_type", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("image_source", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("image_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    """Удаляет каталог продуктов."""
    op.drop_table("products")
