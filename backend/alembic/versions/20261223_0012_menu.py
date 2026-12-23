"""rename the saved portions table from presets to menu

Revision ID: 20261223_0012
Revises: 20261222_0011
Create Date: 2026-12-23

"""

from typing import Sequence, Union

from alembic import op

revision: str = "20261223_0012"
down_revision: Union[str, Sequence[str], None] = "20261222_0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Переименовывает таблицу сохранённых порций в menu. Тестовая схема dev обновляется так же, если она уже есть."""
    op.rename_table("presets", "menu")
    op.execute("ALTER TABLE menu RENAME CONSTRAINT presets_pkey TO menu_pkey")
    op.execute("ALTER SEQUENCE IF EXISTS presets_id_seq RENAME TO menu_id_seq")
    op.execute(
        """
        DO $$
        BEGIN
          IF to_regclass('dev.presets') IS NOT NULL AND to_regclass('dev.menu') IS NULL THEN
            ALTER TABLE dev.presets RENAME TO menu;
            ALTER TABLE dev.menu RENAME CONSTRAINT presets_pkey TO menu_pkey;
            ALTER SEQUENCE IF EXISTS dev.presets_id_seq RENAME TO menu_id_seq;
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    """Возвращает таблице блюд прежнее имя presets."""
    op.execute(
        """
        DO $$
        BEGIN
          IF to_regclass('dev.menu') IS NOT NULL AND to_regclass('dev.presets') IS NULL THEN
            ALTER TABLE dev.menu RENAME TO presets;
            ALTER TABLE dev.presets RENAME CONSTRAINT menu_pkey TO presets_pkey;
            ALTER SEQUENCE IF EXISTS dev.menu_id_seq RENAME TO presets_id_seq;
          END IF;
        END $$;
        """
    )
    op.execute("ALTER SEQUENCE IF EXISTS menu_id_seq RENAME TO presets_id_seq")
    op.execute("ALTER TABLE menu RENAME CONSTRAINT menu_pkey TO presets_pkey")
    op.rename_table("menu", "presets")
