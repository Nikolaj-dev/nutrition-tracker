"""icon cards are searched again for a drawn picture from Pixabay; the icon stays as the fallback

Revision ID: 20261221_0008
Revises: 20261221_0007
Create Date: 2026-12-21

"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261221_0008"
down_revision: Union[str, Sequence[str], None] = "20261221_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Сбрасывает автоматические иконки, чтобы подобрать картинки заново."""
    op.execute("UPDATE products SET image = NULL, image_type = '', image_source = '', image_checked_at = NULL WHERE image_source = 'icon'")


def downgrade() -> None:
    """Снова сбрасывает автоматические картинки."""
    op.execute(
        "UPDATE products SET image = NULL, image_type = '', image_source = '', image_ref = '', image_checked_at = NULL "
        "WHERE image_source = 'web'"
    )
