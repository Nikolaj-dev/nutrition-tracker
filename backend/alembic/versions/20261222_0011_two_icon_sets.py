"""product icons come from two Iconify sets (iconito food + noto); automatic icons are picked again

Revision ID: 20261222_0011
Revises: 20261222_0010
Create Date: 2026-12-22

"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261222_0011"
down_revision: Union[str, Sequence[str], None] = "20261222_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Сбрасывает иконки, чтобы подобрать их из двух наборов."""
    op.execute(
        "UPDATE products SET image = NULL, image_type = '', image_source = '', image_ref = '', image_checked_at = NULL "
        "WHERE image_source = 'icon' OR image_source = ''"
    )


def downgrade() -> None:
    """Сбрасывает автоматические иконки продуктов."""
    op.execute(
        "UPDATE products SET image = NULL, image_type = '', image_source = '', image_ref = '', image_checked_at = NULL "
        "WHERE image_source = 'icon' OR image_ref LIKE 'iconito:%'"
    )
