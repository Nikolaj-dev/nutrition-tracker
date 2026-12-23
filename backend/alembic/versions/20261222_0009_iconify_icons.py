"""product pictures come from one Iconify emoji set (noto); Fluent icons and Pixabay pictures are searched again

Revision ID: 20261222_0009
Revises: 20261221_0008
Create Date: 2026-12-22

"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261222_0009"
down_revision: Union[str, Sequence[str], None] = "20261221_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Переводит картинки продуктов на набор Iconify и сбрасывает старые."""
    op.execute(
        "UPDATE products SET image = NULL, image_type = '', image_source = '', image_ref = '', image_checked_at = NULL "
        "WHERE image_source IN ('icon', 'web') OR (image_source = '' AND image_ref <> '' AND image_ref NOT LIKE 'noto:%')"
    )


def downgrade() -> None:
    """Сбрасывает автоматические картинки продуктов."""
    op.execute(
        "UPDATE products SET image = NULL, image_type = '', image_source = '', image_ref = '', image_checked_at = NULL "
        "WHERE image_source = 'icon'"
    )
