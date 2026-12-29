"""Store regulations, discrepancies, and the complete program index."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002_catalog_evidence"
down_revision = "0001_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("regulations", "discrepancies", "program_index"):
        columns = [
            sa.Column(
                "year",
                sa.String(9),
                sa.ForeignKey("catalog_years.year", ondelete="CASCADE"),
                primary_key=True,
            )
        ]
        if name != "regulations":
            columns.append(sa.Column("id", sa.String(), primary_key=True))
        if name == "program_index":
            columns.extend(
                sa.Column(field, sa.String(), nullable=False)
                for field in ("kind", "title", "college", "trust")
            )
        columns.append(sa.Column("document", JSONB(), nullable=False))
        op.create_table(name, *columns)
    for field in ("id", "kind", "title", "college", "trust"):
        op.create_index(f"ix_program_index_{field}", "program_index", [field])


def downgrade() -> None:
    for name in ("program_index", "discrepancies", "regulations"):
        op.drop_table(name)
