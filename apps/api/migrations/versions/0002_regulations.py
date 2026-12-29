"""Store the year's regulations alongside the manifest. Re-seed to populate old rows."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002_regulations"
down_revision = "0001_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("catalog_years", sa.Column("regulations", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("catalog_years", "regulations")
