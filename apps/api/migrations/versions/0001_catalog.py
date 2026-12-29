"""Create the catalog serving tables."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_catalog"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "catalog_years",
        sa.Column("year", sa.String(9), primary_key=True),
        sa.Column("manifest", JSONB(), nullable=False),
    )
    op.create_table(
        "programs",
        sa.Column(
            "year",
            sa.String(9),
            sa.ForeignKey("catalog_years.year", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("college", sa.String(), nullable=False),
        sa.Column("trust", sa.String(), nullable=False),
        sa.Column("document", JSONB(), nullable=False),
    )
    for column in ("id", "kind", "title", "college", "trust"):
        op.create_index(f"ix_programs_{column}", "programs", [column])
    op.create_table(
        "courses",
        sa.Column(
            "year",
            sa.String(9),
            sa.ForeignKey("catalog_years.year", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("code", sa.String(), primary_key=True),
        sa.Column("subject", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("document", JSONB(), nullable=False),
    )
    for column in ("code", "subject", "title"):
        op.create_index(f"ix_courses_{column}", "courses", [column])
    op.create_table(
        "carolina_core",
        sa.Column(
            "year",
            sa.String(9),
            sa.ForeignKey("catalog_years.year", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("document", JSONB(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("carolina_core")
    op.drop_table("courses")
    op.drop_table("programs")
    op.drop_table("catalog_years")
