"""remember menu dishes from the default plan that were removed

Revision ID: 20261223_0013
Revises: 20261223_0012
Create Date: 2026-12-23

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261223_0013"
down_revision: Union[str, Sequence[str], None] = "20261223_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Заводит таблицу скрытых блюд плана в основной схеме и, если она есть, в тестовой."""
    op.create_table("hidden_defaults", sa.Column("key", sa.String(length=200), primary_key=True))
    op.execute(
        """
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'dev')
             AND to_regclass('dev.hidden_defaults') IS NULL THEN
            CREATE TABLE dev.hidden_defaults (key VARCHAR(200) PRIMARY KEY);
          END IF;
        END $$;
        """
    )


def downgrade() -> None:
    """Убирает таблицу скрытых блюд плана."""
    op.execute("DROP TABLE IF EXISTS dev.hidden_defaults")
    op.drop_table("hidden_defaults")
